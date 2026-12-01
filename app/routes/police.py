import os
import shutil
import uuid
import smtplib
import urllib.parse
from datetime import datetime, date, timedelta
from typing import Optional
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

from fastapi import APIRouter, Depends, Form, Request, status, UploadFile, File
from fastapi.responses import RedirectResponse, JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
import cloudinary.uploader

from app.database import async_session, PoliceVerification, Tenant

router = APIRouter(prefix="/police", tags=["police"])

async def get_db():
    async with async_session() as session:
        yield session

async def save_uploaded_file(file: Optional[UploadFile], subfolder: str) -> Optional[str]:
    if not file or not hasattr(file, "filename") or not file.filename or not file.filename.strip():
        return None
    try:
        ext = os.path.splitext(file.filename)[1]
        unique_filename = f"{uuid.uuid4().hex}{ext}"
        local_path = os.path.join("uploads", subfolder, unique_filename)
        with open(local_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        if os.getenv("CLOUDINARY_CLOUD_NAME"):
            res = cloudinary.uploader.upload(local_path, folder=f"rent_manager/{subfolder}", resource_type="auto")
            return res.get("secure_url")
        return f"/uploads/{subfolder}/{unique_filename}"
    except Exception as e:
        print(f"File upload warning: {e}")
        return None

def send_owner_alert_email(subject: str, body_text: str) -> bool:
    smtp_email = os.getenv("SMTP_EMAIL", "ntn9528146@gmail.com")
    smtp_pass = os.getenv("SMTP_APP_PASSWORD", "rimnaosdpbggdwkj")

    try:
        msg = MIMEMultipart()
        msg['From'] = f"Rent Manager Alert <{smtp_email}>"
        msg['To'] = smtp_email
        msg['Subject'] = subject
        msg.attach(MIMEText(body_text, 'plain'))

        server = smtplib.SMTP('smtp.gmail.com', 587)
        server.starttls()
        server.login(smtp_email.strip(), smtp_pass.replace(" ", "").strip())
        server.send_message(msg)
        server.quit()
        return True
    except Exception as e:
        print(f"Error sending owner alert: {e}")
        return False

@router.post("/add")
async def add_police_verification(
    tenant_id: int = Form(...),
    police_station: str = Form(...),
    verification_ref_no: Optional[str] = Form(""),
    submission_date: str = Form(...),
    status_val: str = Form("Submitted"),
    remarks: Optional[str] = Form(""),
    document: Optional[UploadFile] = File(None),
    db: AsyncSession = Depends(get_db)
):
    doc_path = await save_uploaded_file(document, "police_docs")
    sub_date = date.today()
    if submission_date and submission_date.strip():
        try:
            sub_date = datetime.strptime(submission_date.strip(), "%Y-%m-%d").date()
        except Exception:
            sub_date = date.today()

    record = PoliceVerification(
        tenant_id=tenant_id,
        police_station=police_station.strip(),
        verification_ref_no=(verification_ref_no or "").strip(),
        submission_date=sub_date,
        status=status_val.strip(),
        document_path=doc_path,
        remarks=(remarks or "").strip()
    )
    db.add(record)
    await db.commit()
    return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)

@router.get("/send-expiry-alert/{verification_id}")
async def send_expiry_alert(verification_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(PoliceVerification).where(PoliceVerification.id == verification_id))
    v = result.scalar_one_or_none()
    if not v:
        return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)

    res_t = await db.execute(select(Tenant).where(Tenant.id == v.tenant_id))
    tenant = res_t.scalar_one_or_none()
    if not tenant or not tenant.phone:
        return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)

    expiry_date = v.submission_date + timedelta(days=180)
    days_left = (expiry_date - date.today()).days

    msg = (
        f"Namashkar {tenant.name} ji 🙏\n\n"
        f"Aapke awas hetu police stayapan (Police Verification) ka 6 mahine ka karyakal purna hone wala hai.\n\n"
        f"📋 *Thana:* {v.police_station}\n"
        f"📅 *Valid Till (Expiry):* {expiry_date.strftime('%d %B %Y')}\n"
        f"⏳ *Bache Hue Din:* {days_left} din\n\n"
        f"Kripya niyamit suraksha niyam anusar agle 15 din ke bheetar thane me sampark karke iska navikaran (renewal) karwa lein aur receipt share karein.\n\n"
        f"Aapke sahayog ke liye dhanyawad! 🙏"
    )

    clean_phone = tenant.phone.strip().replace("+", "").replace("-", "").replace(" ", "")
    if len(clean_phone) == 10:
        clean_phone = "91" + clean_phone

    encoded_msg = urllib.parse.quote(msg)
    wa_url = f"whatsapp://send?phone={clean_phone}&text={encoded_msg}"
    return RedirectResponse(url=wa_url, status_code=status.HTTP_303_SEE_OTHER)

# FREE DAILY AUTOMATED CRON ENDPOINT
@router.get("/cron/check-expiries")
async def check_expiries_cron(db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(PoliceVerification)
        .options(selectinload(PoliceVerification.tenant))
    )
    records = result.scalars().all()
    today = date.today()

    # Har active tenant ka sirf latest verification record group karein
    latest_by_tenant = {}
    for v in records:
        if v.tenant and v.tenant.is_active == 1:
            tid = v.tenant.id
            if tid not in latest_by_tenant:
                latest_by_tenant[tid] = v
            else:
                curr_best = latest_by_tenant[tid]
                if (v.submission_date or date.min, v.id) > (curr_best.submission_date or date.min, curr_best.id):
                    latest_by_tenant[tid] = v

    expiring_soon = []
    for tid, v in latest_by_tenant.items():
        expiry_date = v.submission_date + timedelta(days=180)
        days_left = (expiry_date - today).days

        # Sirf latest record ke expire hone me 15 din ya kam bache hone par trigger hoga
        if days_left <= 15:
            expiring_soon.append({
                "tenant_name": v.tenant.name,
                "room_no": v.tenant.room_number,
                "phone": v.tenant.phone,
                "police_station": v.police_station,
                "expiry_date": expiry_date.strftime("%d %B %Y"),
                "days_left": days_left
            })

    if expiring_soon:
        body = "Namaste Nitin ji,\n\nAapke property management portal se police stayapan renewal alert:\n\n"
        for item in expiring_soon:
            if item["days_left"] > 0:
                status_txt = f"{item['days_left']} din bache hain"
            elif item["days_left"] == 0:
                status_txt = "AAJ EXPIRE HO RAHA HAI"
            else:
                status_txt = f"{abs(item['days_left'])} din pehle EXPIRE ho chuka hai"

            body += (
                f"• Kirayedar: {item['tenant_name']} (Room {item['room_no']})\n"
                f"  Phone: {item['phone']}\n"
                f"  Thana: {item['police_station']}\n"
                f"  Expiry Date: {item['expiry_date']} ({status_txt})\n\n"
            )

        body += (
            "Kripya portal open karke kirayedar ko WhatsApp par renewal reminder bhej dein.\n\n"
            "Rent & Property Manager System"
        )

        send_owner_alert_email(
            subject=f"⚠️ [Alert] {len(expiring_soon)} Kirayedaron ka Police Satyapan Expire Hone Wala Hai",
            body_text=body
        )
        return JSONResponse({"status": "alert_sent", "count": len(expiring_soon)})

    return JSONResponse({"status": "no_expiries_in_15_days", "count": 0})

@router.get("/{verification_id}/delete")
async def delete_police_verification(verification_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(PoliceVerification).where(PoliceVerification.id == verification_id))
    v = result.scalar_one_or_none()
    if v:
        await db.delete(v)
        await db.commit()
    return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
