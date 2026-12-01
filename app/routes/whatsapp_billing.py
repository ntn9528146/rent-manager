import os
import urllib.parse
from datetime import datetime, date
from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, asc
from sqlalchemy.orm import selectinload
from typing import List, Optional

from app.database import async_session, Tenant, RentPayment

router = APIRouter(prefix="/billing", tags=["billing"])

DEFAULT_WATER_PER_MONTH = 100.0
DEFAULT_ELEC_UNIT_RATE = 7.5
YOUR_UPI_ID = "7351324716@sbi"
YOUR_NAME = "Nitin Tripathi"

async def get_db():
    async with async_session() as session:
        yield session

def format_month_label(m_str: str) -> str:
    try:
        dt = datetime.strptime(m_str.strip(), "%Y-%m")
        return dt.strftime("%B %Y")
    except Exception:
        return m_str

def get_public_base_url(request: Request) -> str:
    env_url = os.getenv("PUBLIC_APP_URL", "").strip().rstrip("/")
    if env_url:
        return env_url
    req_url = str(request.base_url).rstrip("/")
    if "localhost" in req_url or "127.0.0.1" in req_url:
        return os.getenv("RENDER_EXTERNAL_URL", req_url).rstrip("/")
    return req_url

def build_whatsapp_redirect_page(
    tenant: Tenant,
    months_display_str: str,
    month_count: int,
    total_fixed_rent: float,
    prev_reading: float,
    curr_reading: float,
    elec_amount: float,
    total_water: float,
    other_label: str,
    other_amt: float,
    applied_pending: float,
    pending_breakdown_txt: str,
    applied_minus: float,
    net_payable: float,
    base_url: str
) -> str:
    units = max(0.0, round(curr_reading - prev_reading, 2))
    note_param = urllib.parse.quote(f"Rent-{months_display_str[:15]}")
    name_param = urllib.parse.quote(tenant.name)

    clickable_pay_page = f"{base_url}/billing/pay?amount={net_payable}&name={name_param}&note={note_param}"
    qr_page_link = f"{base_url}/billing/qr?amount={net_payable}&name={name_param}&note={note_param}"

    # Agar ek se zyada mahine ya pending + current hai toh clear combined heading
    if applied_pending > 0 and month_count > 0:
        header_intro = (
            f"Namashkar {tenant.name} ji 🙏\n\n"
            f"Aapke pichhle baki (Pending) aur is mahine ke rent bill ka kul hisaab niche share kar raha hoon:\n\n"
            f"📅 *Current Bill Mahina:* {months_display_str}\n"
        )
    elif applied_pending > 0 and month_count == 0:
        header_intro = (
            f"Namashkar {tenant.name} ji 🙏\n\n"
            f"Aapke pichhle baki (Pending Rent) ka kul hisaab niche share kar raha hoon:\n\n"
            f"📅 *Pending Vivran:* {pending_breakdown_txt or 'Pichhla Baki'}\n"
        )
    else:
        header_intro = (
            f"Namashkar {tenant.name} ji 🙏\n\n"
            f"Aapke is baar ke rent aur utility bill ka hisaab niche share kar raha hoon:\n\n"
            f"📅 *Mahina:* {months_display_str}\n"
        )

    lines = []
    idx = 1
    if month_count > 0:
        lines.append(f"{idx}. Fixed Rent ({month_count} mo): *Rs.{total_fixed_rent}*")
        idx += 1
        lines.append(f"{idx}. Bijli Bill (Last: {prev_reading} se Curr: {curr_reading} | {units} unit): *Rs.{elec_amount}*")
        idx += 1
        lines.append(f"{idx}. Paani Charges ({month_count} mo): *Rs.{total_water}*")
        idx += 1
        if other_amt > 0:
            lines.append(f"{idx}. {other_label}: *Rs.{other_amt}*")
            idx += 1

    if applied_pending > 0:
        pend_detail = f" ({pending_breakdown_txt})" if pending_breakdown_txt else ""
        lines.append(f"{idx}. Pichhla Baki (Pending Dues){pend_detail}: *+Rs.{applied_pending}*")
        idx += 1

    if applied_minus > 0:
        lines.append(f"{idx}. Less / Discount (Minus): *-Rs.{applied_minus}*")
        idx += 1

    body_lines_str = "\n".join(lines)

    msg = (
        f"{header_intro}"
        f"----------------------------------\n"
        f"{body_lines_str}\n"
        f"----------------------------------\n"
        f"👉 *KUL RASHI (NET PAYABLE): Rs.{net_payable}*\n"
        f"----------------------------------\n\n"
        f"📲 *UPI App se Direct Pay Karein:*\n{clickable_pay_page}\n\n"
        f"🖼️ *QR Code Dekhne Ke Liye Click Karein:*\n{qr_page_link}\n\n"
        f"UPI ID: *{YOUR_UPI_ID}*\n"
        f"Payment hone ke baad screenshot isi number par bhej dijiyega. Dhanyawad!"
    )

    clean_phone = tenant.phone.strip().replace("+", "").replace("-", "").replace(" ", "") if tenant.phone else ""
    if len(clean_phone) == 10:
        clean_phone = "91" + clean_phone

    encoded_msg = urllib.parse.quote(msg)
    wa_native_url = f"whatsapp://send?phone={clean_phone}&text={encoded_msg}"
    wa_web_fallback = f"https://wa.me/{clean_phone}?text={encoded_msg}"

    return f"""
    <!DOCTYPE html>
    <html lang="hi">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Bill Ready - Tripathi Home Rent Manager</title>
        <script src="https://cdn.tailwindcss.com"></script>
    </head>
    <body class="bg-slate-950 text-slate-100 flex flex-col min-h-screen">
        <div class="bg-slate-900 border-b border-slate-800 px-4 py-3 flex items-center justify-between">
            <a href="/" class="inline-flex items-center gap-2 bg-indigo-600 hover:bg-indigo-500 text-white font-bold text-xs px-3.5 py-2 rounded-lg shadow">
                <span>←</span> Back to Dashboard
            </a>
            <span class="text-xs text-slate-400 font-semibold">Tripathi Home Rent Manager</span>
        </div>

        <div class="flex-1 flex items-center justify-center px-4">
            <div class="bg-slate-900 border border-emerald-700/50 p-7 rounded-2xl max-w-md w-full text-center space-y-5 shadow-2xl">
                <div class="text-4xl">✅</div>
                <h2 class="text-xl font-bold text-emerald-400">WhatsApp Bill Ready!</h2>
                <p class="text-xs text-slate-300"><b>{tenant.name}</b> ka Net Payable <b>₹{net_payable}</b> WhatsApp par bhejne ke liye taiyar hai.</p>
                
                <div class="space-y-3 pt-2">
                    <a id="wa_app_btn" href="{wa_native_url}" class="block w-full bg-emerald-600 hover:bg-emerald-500 font-bold py-3.5 rounded-xl text-white text-sm shadow-lg">
                        📲 Open WhatsApp App & Send
                    </a>
                    <a href="{wa_web_fallback}" target="_blank" class="block w-full bg-slate-800 hover:bg-slate-700 text-emerald-300 border border-emerald-700/40 font-semibold py-2.5 rounded-xl text-xs">
                        🌐 Open via WhatsApp Web (Desktop)
                    </a>
                    <a href="/" class="block w-full bg-indigo-600/20 hover:bg-indigo-600/30 border border-indigo-500/50 font-bold py-3 rounded-xl text-indigo-300 text-sm">
                        ← Back to Dashboard
                    </a>
                </div>
            </div>
        </div>

        <script>
            setTimeout(function() {{
                window.location.href = "{wa_native_url}";
            }}, 400);
        </script>
    </body>
    </html>
    """

@router.post("/send-whatsapp-bill", response_class=HTMLResponse)
async def send_whatsapp_bill(
    request: Request,
    tenant_id: int = Form(...),
    selected_months: Optional[List[str]] = Form(None),
    curr_reading: Optional[float] = Form(None),
    prev_reading: float = Form(0.0),
    unit_rate: float = Form(DEFAULT_ELEC_UNIT_RATE),
    water_bill: float = Form(DEFAULT_WATER_PER_MONTH),
    other_type: str = Form("Other"),
    other_custom_name: str = Form(""),
    other_charges: float = Form(0.0),
    include_pending: Optional[str] = Form(None),
    pending_amount: float = Form(0.0),
    minus_amount: float = Form(0.0),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    tenant = result.scalar_one_or_none()
    if not tenant:
        return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)

    # Fetch pending breakdown for clear message
    pend_res = await db.execute(
        select(RentPayment)
        .where(RentPayment.tenant_id == tenant_id, RentPayment.status == "Pending")
        .order_by(asc(RentPayment.id))
    )
    pending_rows = pend_res.scalars().all()
    pending_breakdown_txt = ", ".join([f"{r.for_month}: Rs.{r.total_paid}" for r in pending_rows])

    months_list = selected_months or []
    month_count = len(months_list)
    formatted_months_list = [format_month_label(m) for m in months_list]
    months_display_str = ", ".join(formatted_months_list) if formatted_months_list else "Pending Settlement"

    c_read = float(curr_reading) if curr_reading is not None else float(prev_reading)
    units = max(0.0, round(c_read - prev_reading, 2))
    elec_amount = round(units * unit_rate, 2) if month_count > 0 else 0.0
    single_rent = float(tenant.monthly_rent)
    total_fixed_rent = round(single_rent * month_count, 2)
    total_water = round(DEFAULT_WATER_PER_MONTH * month_count, 2)
    other_amt = float(other_charges) if other_charges else 0.0

    applied_pending = round(float(pending_amount), 2) if (include_pending and pending_amount > 0) else 0.0
    applied_minus = round(float(minus_amount), 2) if (minus_amount and minus_amount > 0) else 0.0

    current_bill_only = max(0.0, round(total_fixed_rent + total_water + elec_amount + other_amt - applied_minus, 2)) if month_count > 0 else 0.0
    net_payable = max(0.0, round(current_bill_only + applied_pending - (applied_minus if month_count == 0 else 0.0), 2))

    if other_type == "Water Tanker":
        other_label = "Water Tanker"
    else:
        other_label = other_custom_name.strip() if other_custom_name.strip() else "Other Charges"

    # Sirf tabhi naya DB entry banayein jab naya month select kiya gaya ho (Pending-only reminder par duplicate entry nahi banegi)
    if month_count > 0:
        notes_val = f"Bill ({months_display_str})"
        if other_amt > 0:
            notes_val += f" | {other_label}: Rs.{other_amt}"
        if applied_minus > 0:
            notes_val += f" | Minus/Discount: -Rs.{applied_minus}"

        try:
            payment = RentPayment(
                tenant_id=tenant_id,
                fixed_rent=total_fixed_rent,
                water_bill=total_water,
                electricity_bill=elec_amount,
                other_charges=other_amt,
                total_paid=current_bill_only,
                elec_prev_reading=prev_reading,
                elec_curr_reading=c_read,
                water_prev_reading=0.0,
                water_curr_reading=0.0,
                for_month=months_display_str[:20],
                payment_date=date.today(),
                payment_mode="Pending",
                status="Pending",
                notes=notes_val
            )
            db.add(payment)
            await db.commit()
        except Exception:
            await db.rollback()
            max_id_res = await db.execute(select(func.coalesce(func.max(RentPayment.id), 0)))
            next_id = max_id_res.scalar() + 1
            payment = RentPayment(
                id=next_id,
                tenant_id=tenant_id,
                fixed_rent=total_fixed_rent,
                water_bill=total_water,
                electricity_bill=elec_amount,
                other_charges=other_amt,
                total_paid=current_bill_only,
                elec_prev_reading=prev_reading,
                elec_curr_reading=c_read,
                water_prev_reading=0.0,
                water_curr_reading=0.0,
                for_month=months_display_str[:20],
                payment_date=date.today(),
                payment_mode="Pending",
                status="Pending",
                notes=notes_val
            )
            db.add(payment)
            await db.commit()

    base_url = get_public_base_url(request)
    return build_whatsapp_redirect_page(
        tenant=tenant,
        months_display_str=months_display_str,
        month_count=month_count,
        total_fixed_rent=total_fixed_rent,
        prev_reading=prev_reading,
        curr_reading=c_read,
        elec_amount=elec_amount,
        total_water=total_water,
        other_label=other_label,
        other_amt=other_amt,
        applied_pending=applied_pending,
        pending_breakdown_txt=pending_breakdown_txt,
        applied_minus=applied_minus,
        net_payable=net_payable,
        base_url=base_url
    )

# FIFO BULK & PARTIAL PAYMENT SETTLEMENT (Month-wise auto Paid & remaining balance stays Pending)
@router.post("/settle-bulk-payment")
async def settle_bulk_payment(
    tenant_id: int = Form(...),
    received_amount: float = Form(...),
    payment_mode: str = Form("Online Paid"),
    receiver_note: str = Form(""),
    db: AsyncSession = Depends(get_db)
):
    if received_amount <= 0:
        return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)

    # Purane se naye kram (FIFO) mein sabhi Pending records nikalein
    res = await db.execute(
        select(RentPayment)
        .where(RentPayment.tenant_id == tenant_id, RentPayment.status == "Pending")
        .order_by(asc(RentPayment.for_month), asc(RentPayment.id))
    )
    pending_list = res.scalars().all()

    remaining_cash = round(float(received_amount), 2)
    today_str = date.today().strftime("%d-%b-%Y")
    mode_label = "Cash" if payment_mode == "Cash Paid" else "Online / UPI"
    extra_tag = f" ({receiver_note.strip()})" if receiver_note.strip() else ""

    for p in pending_list:
        if remaining_cash <= 0:
            break

        due = round(float(p.total_paid or 0.0), 2)
        if due <= 0:
            p.status = payment_mode
            p.payment_mode = mode_label
            continue

        if remaining_cash >= due:
            # Poora mahina clear -> Paid mark karein
            p.status = payment_mode
            p.payment_mode = mode_label
            p.payment_date = date.today()
            old_note = (p.notes or "").strip()
            p.notes = f"{old_note} | Full Paid Rs.{due} on {today_str}{extra_tag}".strip(" |")
            remaining_cash = round(remaining_cash - due, 2)
        else:
            # Partial Payment: Jitna pay hua uska Paid record banayein, aur baki bacha amount Pending rahega
            paid_part = remaining_cash
            balance_left = round(due - paid_part, 2)

            # Current row ko remaining balance ke saath Pending hi rakhein
            p.total_paid = balance_left
            old_note = (p.notes or "").strip()
            p.notes = f"{old_note} | Paid Rs.{paid_part} on {today_str}{extra_tag}, Balance Rs.{balance_left} Pending".strip(" |")

            # Paid hisse ki alag Paid receipt entry banayein taaki hisaab saaf dikhe
            try:
                paid_entry = RentPayment(
                    tenant_id=p.tenant_id,
                    fixed_rent=paid_part,
                    water_bill=0.0,
                    electricity_bill=0.0,
                    other_charges=0.0,
                    total_paid=paid_part,
                    elec_prev_reading=p.elec_prev_reading,
                    elec_curr_reading=p.elec_curr_reading,
                    water_prev_reading=0.0,
                    water_curr_reading=0.0,
                    for_month=f"{p.for_month} (Part)"[:20],
                    payment_date=date.today(),
                    payment_mode=mode_label,
                    status=payment_mode,
                    notes=f"Partial Paid Rs.{paid_part} for {p.for_month}{extra_tag}"
                )
                db.add(paid_entry)
            except Exception:
                pass

            remaining_cash = 0.0

    await db.commit()
    return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)

@router.get("/resend-whatsapp/{payment_id}", response_class=HTMLResponse)
async def resend_whatsapp_bill(payment_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(RentPayment)
        .options(selectinload(RentPayment.tenant))
        .where(RentPayment.id == payment_id)
    )
    p = result.scalar_one_or_none()
    if not p or not p.tenant:
        return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)

    # Check other pending dues of this tenant as well
    pend_res = await db.execute(
        select(RentPayment)
        .where(RentPayment.tenant_id == p.tenant_id, RentPayment.status == "Pending", RentPayment.id != p.id)
        .order_by(asc(RentPayment.id))
    )
    other_pending = pend_res.scalars().all()
    other_pending_sum = round(sum(float(x.total_paid or 0) for x in other_pending), 2)
    other_pending_txt = ", ".join([f"{x.for_month}: Rs.{x.total_paid}" for x in other_pending])

    gross = float(p.fixed_rent or 0) + float(p.water_bill or 0) + float(p.electricity_bill or 0) + float(p.other_charges or 0)
    net_saved = float(p.total_paid or 0)
    minus_inferred = max(0.0, round(gross - net_saved, 2))
    combined_net = round(net_saved + other_pending_sum, 2)

    base_url = get_public_base_url(request)
    return build_whatsapp_redirect_page(
        tenant=p.tenant,
        months_display_str=p.for_month,
        month_count=1,
        total_fixed_rent=float(p.fixed_rent or 0),
        prev_reading=float(p.elec_prev_reading or 0),
        curr_reading=float(p.elec_curr_reading or 0),
        elec_amount=float(p.electricity_bill or 0),
        total_water=float(p.water_bill or 0),
        other_label="Other / Tanker",
        other_amt=float(p.other_charges or 0),
        applied_pending=other_pending_sum,
        pending_breakdown_txt=other_pending_txt,
        applied_minus=minus_inferred,
        net_payable=combined_net,
        base_url=base_url
    )

@router.get("/pay", response_class=HTMLResponse)
@router.get("/qr", response_class=HTMLResponse)
async def tenant_pay_page(amount: float, name: str = "Kirayedar", note: str = "Rent"):
    upi_intent = f"upi://pay?pa={YOUR_UPI_ID}&pn={urllib.parse.quote(YOUR_NAME)}&am={amount}&cu=INR&tn={urllib.parse.quote(note)}"
    qr_img = f"https://api.qrserver.com/v1/create-qr-code/?size=320x320&data={urllib.parse.quote(upi_intent)}"
    return f"""
    <!DOCTYPE html>
    <html lang="hi">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Pay Rent - ₹{amount}</title>
        <script src="https://cdn.tailwindcss.com"></script>
    </head>
    <body class="bg-slate-950 text-slate-100 flex items-center justify-center min-h-screen px-4">
        <div class="bg-slate-900 border border-slate-800 p-6 rounded-2xl max-w-sm w-full text-center space-y-4 shadow-2xl">
            <h1 class="text-lg font-bold text-indigo-400">Tripathi Home • Rent Payment</h1>
            <p class="text-xs text-slate-400">Kirayedar: <b class="text-white">{name}</b> | {note}</p>
            <div class="bg-slate-950 border border-emerald-600/40 py-3 rounded-xl">
                <span class="text-xs text-slate-400 block">Net Payable Amount</span>
                <span class="text-3xl font-black text-emerald-400">₹{amount}</span>
            </div>
            <div class="bg-white p-3 rounded-xl inline-block shadow-lg">
                <img src="{qr_img}" alt="Scan QR" class="w-52 h-52 mx-auto">
            </div>
            <p class="text-xs text-slate-300">UPI ID: <b class="text-amber-300 select-all">{YOUR_UPI_ID}</b> ({YOUR_NAME})</p>
            <a href="{upi_intent}" class="block w-full bg-emerald-600 hover:bg-emerald-500 font-bold py-3.5 rounded-xl text-white text-sm shadow-lg">
                📲 Pay Now (GPay / PhonePe / Paytm)
            </a>
        </div>
    </body>
    </html>
    """

@router.post("/update-payment-status")
async def update_payment_status(
    payment_id: int = Form(...),
    pay_status: str = Form(...),
    cash_receiver: str = Form(""),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(RentPayment).where(RentPayment.id == payment_id))
    payment = result.scalar_one_or_none()
    if payment:
        payment.status = pay_status
        if pay_status == "Cash Paid":
            payment.payment_mode = "Cash"
            if cash_receiver.strip():
                payment.notes = f"Cash given to: {cash_receiver.strip()}"
        elif pay_status == "Online Paid":
            payment.payment_mode = "Online / UPI"
        else:
            payment.payment_mode = "Pending"
        await db.commit()
    return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
