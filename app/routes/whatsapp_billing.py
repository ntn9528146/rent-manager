import urllib.parse
from datetime import datetime, date
from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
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

@router.post("/send-whatsapp-bill", response_class=HTMLResponse)
async def send_whatsapp_bill(
    request: Request,
    tenant_id: int = Form(...),
    selected_months: List[str] = Form(...),
    curr_reading: float = Form(...),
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

    month_count = max(1, len(selected_months))
    formatted_months_list = [format_month_label(m) for m in selected_months]
    months_display_str = ", ".join(formatted_months_list)

    units = max(0.0, round(curr_reading - prev_reading, 2))
    elec_amount = round(units * unit_rate, 2)
    single_rent = float(tenant.monthly_rent)
    total_fixed_rent = round(single_rent * month_count, 2)
    total_water = round(DEFAULT_WATER_PER_MONTH * month_count, 2)
    other_amt = float(other_charges) if other_charges else 0.0

    applied_pending = round(float(pending_amount), 2) if (include_pending and pending_amount > 0) else 0.0
    applied_minus = round(float(minus_amount), 2) if (minus_amount and minus_amount > 0) else 0.0

    current_bill_only = max(0.0, round(total_fixed_rent + total_water + elec_amount + other_amt - applied_minus, 2))
    net_payable = max(0.0, round(current_bill_only + applied_pending, 2))

    if other_type == "Water Tanker":
        other_label = "Water Tanker"
    else:
        other_label = other_custom_name.strip() if other_custom_name.strip() else "Other Charges"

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
            elec_curr_reading=curr_reading,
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
            elec_curr_reading=curr_reading,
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

    base_url = str(request.base_url).rstrip("/")
    note_param = urllib.parse.quote(f"Rent-{formatted_months_list[0]}")
    name_param = urllib.parse.quote(tenant.name)
    clickable_pay_page = f"{base_url}/billing/pay?amount={net_payable}&name={name_param}&note={note_param}"

    upi_url = f"upi://pay?pa={YOUR_UPI_ID}&pn={urllib.parse.quote(YOUR_NAME)}&am={net_payable}&cu=INR&tn={note_param}"
    qr_view_url = f"https://api.qrserver.com/v1/create-qr-code/?size=400x400&data={urllib.parse.quote(upi_url)}"

    item_no = 5
    extra_lines = ""
    if applied_pending > 0:
        extra_lines += f"{item_no}. Pichhla Baki (Previous Pending): *+₹{applied_pending}*\n"
        item_no += 1
    if applied_minus > 0:
        extra_lines += f"{item_no}. Less / Adjustment (Minus): *-₹{applied_minus}*\n"

    msg = (
        f"Namashkar {tenant.name} ji 🙏\n\n"
        f"Aapke is baar ke rent aur utility bill ka hisaab niche share kar raha hoon:\n\n"
        f"📅 *Mahina:* {months_display_str}\n"
        f"----------------------------------\n"
        f"1. Fixed Rent: *₹{total_fixed_rent}*\n"
        f"2. Bijli Bill (Last: {prev_reading} se Curr: {curr_reading} | {units} unit): *₹{elec_amount}*\n"
        f"3. Paani Charges: *₹{total_water}*\n"
        f"4. {other_label}: *₹{other_amt}*\n"
        f"{extra_lines}"
        f"----------------------------------\n"
        f"👉 *Kul Rashi (Net Payable): ₹{net_payable}*\n"
        f"----------------------------------\n\n"
        f"📲 *UPI App se Direct Pay Karein (GPay / PhonePe / Paytm):*\n{clickable_pay_page}\n\n"
        f"🖼️ *Scan QR Code:*\n{qr_view_url}\n\n"
        f"UPI ID: *{YOUR_UPI_ID}*\n"
        f"Payment hone ke baad screenshot isi number par bhej dijiyega. Dhanyawad!"
    )

    clean_phone = tenant.phone.strip().replace("+", "").replace("-", "").replace(" ", "") if tenant.phone else ""
    if len(clean_phone) == 10:
        clean_phone = "91" + clean_phone

    encoded_msg = urllib.parse.quote(msg)
    # Direct Native WhatsApp App Deep Link (bina web page khole direct app open karega)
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
        <!-- Top Sticky Back Header -->
        <div class="bg-slate-900 border-b border-slate-800 px-4 py-3 flex items-center justify-between">
            <a href="/" class="inline-flex items-center gap-2 bg-indigo-600 hover:bg-indigo-500 text-white font-bold text-xs px-3.5 py-2 rounded-lg shadow">
                <span>←</span> Back to Dashboard
            </a>
            <span class="text-xs text-slate-400 font-semibold">Tripathi Home Rent Manager</span>
        </div>

        <div class="flex-1 flex items-center justify-center px-4">
            <div class="bg-slate-900 border border-emerald-700/50 p-7 rounded-2xl max-w-md w-full text-center space-y-5 shadow-2xl">
                <div class="text-4xl">✅</div>
                <h2 class="text-xl font-bold text-emerald-400">Bill Saved!</h2>
                <p class="text-xs text-slate-300"><b>{tenant.name}</b> ka Net Bill <b>₹{net_payable}</b> save ho gaya hai.</p>
                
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
            // Mobile par seedhe WhatsApp App kholega, aapki Rent Manager app peeche Back screen par safe rahegi
            setTimeout(function() {{
                window.location.href = "{wa_native_url}";
            }}, 400);
        </script>
    </body>
    </html>
    """

@router.get("/pay", response_class=HTMLResponse)
async def tenant_pay_page(amount: float, name: str = "Kirayedar", note: str = "Rent"):
    upi_intent = f"upi://pay?pa={YOUR_UPI_ID}&pn={urllib.parse.quote(YOUR_NAME)}&am={amount}&cu=INR&tn={urllib.parse.quote(note)}"
    qr_img = f"https://api.qrserver.com/v1/create-qr-code/?size=300x300&data={urllib.parse.quote(upi_intent)}"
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
            <h1 class="text-lg font-bold text-indigo-400">Rent & Utility Payment</h1>
            <p class="text-xs text-slate-400">Kirayedar: <b class="text-white">{name}</b> | {note}</p>
            <div class="bg-slate-950 border border-emerald-600/40 py-3 rounded-xl">
                <span class="text-xs text-slate-400 block">Net Payable Amount</span>
                <span class="text-3xl font-black text-emerald-400">₹{amount}</span>
            </div>
            <div class="bg-white p-3 rounded-xl inline-block">
                <img src="{qr_img}" alt="Scan QR" class="w-48 h-48 mx-auto">
            </div>
            <p class="text-xs text-slate-300">UPI ID: <b class="text-amber-300">{YOUR_UPI_ID}</b> ({YOUR_NAME})</p>
            <a href="{upi_intent}" class="block w-full bg-emerald-600 hover:bg-emerald-500 font-bold py-3 rounded-xl text-white text-sm shadow-lg">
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
