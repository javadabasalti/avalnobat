#javad
import datetime
import jdatetime
import random
import time
import logging
import requests
from django.conf import settings
from django.db import transaction, OperationalError
from django.shortcuts import render, get_object_or_404, redirect
from django.utils import timezone
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.views.decorators.csrf import csrf_exempt
from .models import DoctorProfile, DoctorAvailability, Appointment, TimeSlotException, Review,Holiday
from .forms import DoctorAvailabilityForm, AppointmentBookingForm, ReviewForm
from django.urls import reverse
from django.db.models import Q
from django.db.models import Q, Avg
from django.http import HttpResponse
import pytz
import openpyxl
from .decorators import doctor_required, secretary_required
from itertools import groupby
from operator import attrgetter

def _get_doctor_profile(user):
    """
    Helper function to get the doctor profile for a doctor or secretary.
    """
    if user.user_type == 'DOCTOR':
        return user.doctor_profile
    elif user.user_type == 'SECRETARY':
        return user.doctor
    return None

def doctor_list(request):
    """
    نمایش لیست تمام پزشکان با قابلیت جستجو.
    """
    queryset = DoctorProfile.objects.select_related('user', 'specialty').prefetch_related('availabilities').annotate(
        average_rating=Avg('appointments__review__rating')
    ).all()
    query = request.GET.get('q')

    if query:
        # Split the search query into individual, non-empty words
        search_terms = [term for term in query.split() if term]
        for term in search_terms:
            # For each term, filter the queryset cumulatively
            queryset = queryset.filter(
                Q(user__first_name__icontains=term) |
                Q(user__last_name__icontains=term) |
                Q(specialty__name__icontains=term) |
                Q(address__icontains=term)
            )

    context = {
        'doctors': queryset,
        'page_title':'سایت نوبت دهی پزشکان (اول نوبت)'
    }
    return render(request, 'booking/doctor_list.html', context)

def doctor_detail(request, pk):
    """
    نمایش جزئیات یک پزشک خاص و تقویم نوبت‌دهی او بر اساس تاریخ شمسی.
    """
    doctor = get_object_or_404(DoctorProfile.objects.select_related('user', 'specialty'), pk=pk)
    availabilities = doctor.availabilities.filter(is_active=True)
    reviews = Review.objects.filter(appointment__doctor=doctor)
    average_rating = reviews.aggregate(Avg('rating'))['rating__avg']

    # محاسبه تقویم برای 45 روز آینده
    today = datetime.date.today()
    booking_days = doctor.booking_days
    now = timezone.now()  # زمان فعلی برای محاسبه انقضا

    j_to_model_weekday_map = {
        0: 5, 1: 6, 2: 0, 3: 1, 4: 2, 5: 3, 6: 4
    }

    jalali_day_names = ["شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه"]

    available_days = []
    for i in range(booking_days):
        current_gregorian_date = today + datetime.timedelta(days=i)
        current_jalali_date = jdatetime.date.fromgregorian(date=current_gregorian_date)
        #------------تعطیلات 1405
        jalali_string = current_jalali_date.strftime("%Y/%m/%d")  # تاریخ با فرمت 1405/01/13
        parts = jalali_string.replace('-', '/').split('/')
        month = int(parts[1])  # فقط ماه
        day = int(parts[2])    # فقط روز
        is_holiday, occasion = Holiday.is_holiday(
            month, 
            day
        )
       
        if is_holiday: continue  # روز تعطیل رو نشون نده برای رزرو
        #--------------------------------------------------------
        model_weekday = j_to_model_weekday_map[current_jalali_date.weekday()]

        daily_availabilities = availabilities.filter(day_of_week=model_weekday)

        if daily_availabilities.exists():
            total_capacity = sum(da.visit_count for da in daily_availabilities)
            if total_capacity > 0:
                # ========== اصلاح مهم ==========
                # نوبت‌های قطعی (تکمیل شده و رزرو شده با پرداخت)
                confirmed_count = Appointment.objects.filter(
                    doctor=doctor,
                    appointment_datetime__date=current_gregorian_date,
                    status__in=[1, 2]  # فقط رزرو شده و تکمیل شده
                ).count()
                
                # نوبت‌های در انتظار پرداخت که هنوز منقضی نشده اند (کمتر از 30 دقیقه)
                pending_not_expired_count = Appointment.objects.filter(
                    doctor=doctor,
                    appointment_datetime__date=current_gregorian_date,
                    status=4,  # در انتظار پرداخت
                    created_at__gte=now - timedelta(minutes=20)  # کمتر از 30 دقیقه
                ).count()
                
                # محاسبه کل نوبت‌های گرفته شده (غیر قابل رزرو)
                booked_count = confirmed_count + pending_not_expired_count
                
                # نوبت‌های منقضی شده (در انتظار پرداخت بیش از 30 دقیقه) - اینها آزاد هستند
                expired_count = Appointment.objects.filter(
                    doctor=doctor,
                    appointment_datetime__date=current_gregorian_date,
                    status=4,
                    created_at__lt=now - timedelta(minutes=20)
                ).count()
                
                # ظرفیت قابل استفاده = ظرفیت کل - نوبت‌های گرفته شده
                # (نوبت‌های منقضی شده از ظرفیت کم نمی‌شوند چون آزاد شده‌اند)
                if booked_count < total_capacity:
                    day_info = {
                        'date': current_gregorian_date,
                        'jalali_day_name': jalali_day_names[current_jalali_date.weekday()],
                        'available_slots': total_capacity - booked_count,  # تعداد نوبت خالی
                        'expired_slots': expired_count  # تعداد نوبت‌های سوخته (اختیاری)
                    }
                    available_days.append(day_info)

    context = {
        'doctor': doctor,
        'available_days': available_days,
        'average_rating': average_rating,
        'page_title': f'پروفایل دکتر {doctor.user.get_full_name()}'
    }
    return render(request, 'booking/doctor_detail.html', context)

@login_required
def doctor_dashboard(request):
    """
    داشبورد پزشک برای مدیریت زمان‌بندی کاری.
    """
    if request.user.user_type == 'DOCTOR':
        doctor_profile = request.user.doctor_profile
    elif request.user.user_type == 'SECRETARY':
        return redirect('booking:daily_patients')
    else:
        return redirect('booking:doctor_list')

    if request.method == 'POST':
        form = DoctorAvailabilityForm(request.POST)
        if form.is_valid():
            availability = form.save(commit=False)
            availability.doctor = doctor_profile
            availability.save()
            return redirect('booking:doctor_dashboard')
    else:
        form = DoctorAvailabilityForm()

    availabilities = DoctorAvailability.objects.filter(doctor=doctor_profile).order_by('day_of_week', 'start_time')

    context = {
        'form': form,
        'availabilities': availabilities,
        'page_title': 'داشبورد مدیریت زمان‌بندی'
    }
    return render(request, 'booking/doctor_dashboard.html', context)

@login_required
@doctor_required
def edit_availability(request, pk):
    availability = get_object_or_404(DoctorAvailability, pk=pk, doctor=request.user.doctor_profile)
    if request.method == 'POST':
        form = DoctorAvailabilityForm(request.POST, instance=availability)
        if form.is_valid():
            form.save()
            return redirect('booking:doctor_oard')
    else:
        form = DoctorAvailabilityForm(instance=availability)

    context = {
        'form': form,
        'page_title': 'ویرایش برنامه کاری'
    }
    return render(request, 'booking/edit_availability.html', context)

@login_required
def delete_availability(request, pk):
    availability = get_object_or_404(DoctorAvailability, pk=pk, doctor=request.user.doctor_profile)
    if request.method == 'POST':
        availability.delete()
        return redirect('booking:doctor_dashboard')

    context = {
        'availability': availability,
        'page_title': 'تایید حذف برنامه کاری'
    }
    return render(request, 'booking/delete_availability.html', context)

@login_required
def toggle_availability(request, pk):
    availability = get_object_or_404(DoctorAvailability, pk=pk, doctor=request.user.doctor_profile)
    availability.is_active = not availability.is_active
    availability.save()
    return redirect('booking:doctor_dashboard')
# booking/views.py - اصلاح تابع book_appointment

def book_appointment(request, pk, date):
    """
    نمایش تمام ساعات (خالی و پر) و پردازش رزرو نوبت.
    حالا نوبت‌های در حال انتظار (30 دقیقه گذشته) را هم قابل انتخاب می‌کند.
    """
    doctor = get_object_or_404(DoctorProfile, pk=pk)
    try:
        jalali_date = jdatetime.datetime.strptime(date, '%Y-%m-%d').date()
        target_date = jalali_date.togregorian()
    except ValueError:
        return redirect('booking:doctor_detail', pk=doctor.pk)

    day_of_week = target_date.weekday()
    availabilities = DoctorAvailability.objects.filter(doctor=doctor, day_of_week=day_of_week, is_active=True)

    if not availabilities.exists():
        return redirect('booking:doctor_detail', pk=doctor.pk)

    all_slots = []
    now = timezone.now()
    
    # نوبت‌های قطعی (تکمیل شده و رزرو شده با پرداخت)
    confirmed_datetimes = list(Appointment.objects.filter(
        doctor=doctor,
        appointment_datetime__date=target_date,
        status__in=[1, 2]  # فقط رزرو شده و تکمیل شده
    ).values_list('appointment_datetime', flat=True))
    
    # نوبت‌های در انتظار پرداخت
    pending_datetimes = list(Appointment.objects.filter(
        doctor=doctor,
        appointment_datetime__date=target_date,
        status=4,  # در انتظار پرداخت
        created_at__gte=now - timedelta(minutes=20)  # فقط نوبت‌های 20 دقیقه اخیر
    ).values_list('appointment_datetime', flat=True))
    
    # نوبت‌های منقضی شده (در انتظار پرداخت بیش از 20 دقیقه) - اینها آزاد می‌شوند
    expired_pending_datetimes = list(Appointment.objects.filter(
        doctor=doctor,
        appointment_datetime__date=target_date,
        status=4,  # در انتظار پرداخت
        created_at__lt=now - timedelta(minutes=20)  # بیش از 20 دقیقه گذشته
    ).values_list('appointment_datetime', flat=True))

    canceled_slots = list(TimeSlotException.objects.filter(
        doctor=doctor,
        datetime_slot__date=target_date
    ).values_list('datetime_slot', flat=True))

    for avail in availabilities:
        duration = (datetime.datetime.combine(target_date, avail.end_time) - datetime.datetime.combine(target_date, avail.start_time))
        interval = duration / avail.visit_count if avail.visit_count > 1 else duration
        current_time_naive = datetime.datetime.combine(target_date, avail.start_time)
        for i in range(avail.visit_count):
            current_time_aware = timezone.make_aware(current_time_naive)
            
            # تعیین وضعیت اسلات با منطق جدید
            if current_time_aware in confirmed_datetimes:
                status = 'confirmed_booked'  # قطعا رزرو شده
            elif current_time_aware in pending_datetimes:
                status = 'pending'  # در انتظار پرداخت (قابل رزرو مجدد؟)
                # بررسی کنیم که آیا کاربر قبلاً این نوبت را در حال رزرو دارد؟
                if request.session.get('pending_appointment_id'):
                    try:
                        pending_app = Appointment.objects.get(id=request.session['pending_appointment_id'])
                        if pending_app.appointment_datetime == current_time_aware:
                            status = 'my_pending'  # نوبت خود کاربر
                    except:
                        pass
            elif current_time_aware in expired_pending_datetimes:
                status = 'available'  # این نوبت منقضی شده و آزاد است
            elif current_time_aware in canceled_slots:
                status = 'canceled'
            else:
                # بررسی ظرفیت باقیمانده
                booked_count = Appointment.objects.filter(
                    doctor=doctor,
                    appointment_datetime=current_time_aware,
                    status__in=[1, 2]  # فقط نوبت‌های قطعی
                ).count()
                
                if booked_count < 1:  # هر اسلات فقط یک نوبت
                    status = 'available'
                else:
                    status = 'full'
                    
            all_slots.append({'time': current_time_aware, 'status': status})
            current_time_naive += interval

    # اضافه کردن پیام توضیحی برای کاربر
    show_warning = any(slot['status'] == 'pending' for slot in all_slots)
    
    if request.method == 'POST':
        form = AppointmentBookingForm(request.POST)
        selected_slot_str = request.POST.get('selected_slot')

        if form.is_valid() and selected_slot_str:
            appointment_datetime = datetime.datetime.fromisoformat(selected_slot_str)

            try:
                with transaction.atomic():
                    # بررسی اینکه آیا این نوبت قابل رزرو است
                    # (تکمیل شده یا در انتظار پرداخت بیش از 30 دقیقه)
                    conflicting_appointment = Appointment.objects.filter(
                        doctor=doctor, 
                        appointment_datetime=appointment_datetime,
                        status__in=[1, 2]  # فقط نوبت‌های قطعی
                    ).exists()
                    
                    if conflicting_appointment:
                        raise ValueError("این نوبت قبلاً به طور کامل رزرو شده است.")
                    
                    # اگر نوبت در انتظار پرداخت است و بیش از 30 دقیقه از آن گذشته، می‌توانیم آن را بگیریم
                    pending_appointment = Appointment.objects.filter(
                        doctor=doctor,
                        appointment_datetime=appointment_datetime,
                        status=4,
                        created_at__lt=timezone.now() - timedelta(minutes=20)
                    ).first()
                    
                    if pending_appointment:
                        # حذف نوبت منقضی شده و ایجاد نوبت جدید برای کاربر جدید
                        pending_appointment.delete()
                        appointment = form.save(commit=False)
                        appointment.doctor = doctor
                        appointment.appointment_datetime = appointment_datetime
                        appointment.status = 4
                        appointment.save()
                    else:
                        # رزرو عادی
                        if Appointment.objects.filter(doctor=doctor, appointment_datetime=appointment_datetime, status__in=[1, 4]).exists():
                            raise ValueError("این نوبت لحظاتی پیش رزرو شد.")
                        
                        appointment = form.save(commit=False)
                        appointment.doctor = doctor
                        appointment.appointment_datetime = appointment_datetime
                        appointment.status = 4
                        appointment.save()

                    # ... ادامه کد ارسال OTP و ...
                    try:
                        AMOOT_SMS_API_TOKEN=settings.AMOOT_SMS_API_TOKEN
                        AMOOT_SMS_API_URL=settings.AMOOT_SMS_API_URL
                        otp_code = str(random.randint(10000, 99999))
                        pattern_values = f"{otp_code},{otp_code}" 
                        request.session['otp_code'] = otp_code
                        request.session['pending_appointment_id'] = appointment.id
                        payload = {
                               'token': AMOOT_SMS_API_TOKEN,
                               'Mobile': appointment.patient_phone,
                               'PatternCodeID':5151,
                               'PatternValues': pattern_values,
                            }
                        response=requests.post(AMOOT_SMS_API_URL,data=payload)
                    except requests.exceptions.RequestException as e:
                        print("خطا در ارسال پیامک:", e)
                    return redirect('booking:verify_appointment')

            except ValueError as e:
                error_message = str(e)
                context = {
                    'doctor': doctor, 'date': target_date, 'all_slots': all_slots,
                    'form': form, 'page_title': 'خطا در رزرو نوبت', 'error': error_message,
                    'show_warning': show_warning
                }
                return render(request, 'booking/book_appointment.html', context)

    else:
        form = AppointmentBookingForm()

    context = {
        'doctor': doctor, 
        'date': target_date, 
        'all_slots': all_slots,
        'form': form,
        'show_warning': show_warning,
        'warning_message': 'نوبت‌های با وضعیت "در انتظار" مربوط به کاربرانی است که فرآیند پرداخت را کامل نکرده‌اند. در صورت انتخاب، پس از 30 دقیقه آزاد می‌شوند.'
    }
    return render(request, 'booking/book_appointment.html', context)

from django.contrib.auth import get_user_model
User = get_user_model()

def verify_appointment(request):
    """
تایید شماره همراه با کد یک‌بار مصرف  session.
    """
    pending_appointment_id = request.session.get('pending_appointment_id')
    if not pending_appointment_id:
        return redirect('booking:doctor_list') # اگر نوبتی در حال رزرو نباشد

    appointment = get_object_or_404(Appointment, pk=pending_appointment_id)

    if request.method == 'POST':
        otp_from_user = request.POST.get('otp')
        otp_from_session = request.session.get('otp_code')

        if otp_from_user == otp_from_session:
            # Find or create a patient user with the phone number
            patient_user, created = User.objects.get_or_create(
                username=appointment.patient_phone,
                defaults={
                    'first_name': appointment.patient_name,
                    'user_type': 'PATIENT'
                }
            )
            # Assign the patient to the appointment
            appointment.patient = patient_user
            appointment.save()

            # Store the phone number for the payment page to pick up
            request.session['verified_patient_phone'] = appointment.patient_phone

            return redirect('booking:payment_page')
        else:
            # کد اشتباه است
            return render(request, 'booking/verify_appointment.html', {'error': 'کد وارد شده صحیح نمی‌باشد.'})

    return render(request, 'booking/verify_appointment.html', {'page_title': 'تأیید نوبت'})

MELLAT_BANK_ERRORS = {
    '0': 'تراکنش با موفقیت انجام شد',
    '11': 'شماره کارت نامعتبر است',
    '12': 'موجودی کافی نیست',
    '13': 'رمز نادرست است',
    '14': 'تعداد دفعات وارد کردن رمز بیش از حد مجاز است',
    '15': 'کارت نامعتبر است',
    '16': 'دفعات برداشت وجه بیش از حد مجاز است',
    '17': 'کاربر از انجام تراکنش منصرف شده است',
    '18': 'تاریخ انقضای کارت گذشته است',
    '19': 'مبلغ برداشت وجه بیش از حد مجاز است',
    '21': 'پذیرنده نامعتبر است',
    '23': 'خطای امنیتی رخ داده است',
    '24': 'اطلاعات کاربری پذیرنده نامعتبر است',
    '25': 'مبلغ نامعتبر است',
    '31': 'پاسخ نامعتبر است',
    '32': 'فرمت اطلاعات وارد شده صحیح نمی باشد',
    '33': 'حساب نامعتبر است',
    '34': 'خطای سیستمی',
    '35': 'تاریخ نامعتبر است',
    '41': 'شماره درخواست تکراری است',
    '42': 'تراکنش Sale یافت نشد',
    '43': 'قبلا درخواست Verify داده شده است',
    '44': 'درخواست Verfiy یافت نشد',
    '45': 'تراکنش Settle (تسویه) شده است',
    '46': 'تراکنش Settle (تسویه)نشده است',
    '47': 'تراکنش Settle یافت نشد',
    '48': 'تراکنش Reverse شده است',
    '49': 'تراکنش Refund یافت نشد',
    '51': 'تراکنش تکراری است',
    '54': 'تراکنش مرجع موجود نیست',
    '55': 'تراکنش نامعتبر است',
    '61': 'خطا در واریز',
    '111': 'صادر کننده کارت نامعتبر است',
    '112': 'خطای سوییچ صادر کننده کارت',
    '113': 'پاسخی از صادر کننده کارت دریافت نشد',
    '114': 'دارنده کارت مجاز به انجام این تراکنش نیست',
    '412': 'شناسه قبض نادرست است',
    '413': 'شناسه پرداخت نادرست است',
    '414': 'سازمان صادر کننده قبض نامعتبر است',
    '415': 'زمان جلسه کاری به پایان رسیده است',
    '416': 'خطا در ثبت اطلاعات',
    '417': 'شناسه پرداخت کننده نامعتبر است',
    '418': 'اشکال در تعریف اطلاعات مشتری',
    '419': 'تعداد دفعات ورود اطلاعات از حد مجاز گذشته است',
    '421': 'IP نامعتبر است',
}

def payment_page(request):
    """
    Initiates a payment request with the Beh Pardakht gateway.
    """
    pending_appointment_id = request.session.get('pending_appointment_id')
    if not pending_appointment_id:
        return redirect('booking:doctor_list')

    # 🟢 خطوط ۱۸-۲۲: تبدیل امن شناسه سفارش به عدد صحیح
    try:
        order_id_int = int(pending_appointment_id)
    except (ValueError, TypeError):
        error_message = "خطا: شناسه سفارش برای ارسال به بانک نامعتبر است."
        return render(request, 'booking/payment_page.html', {'error_message': error_message})

    appointment = get_object_or_404(Appointment, pk=order_id_int) # استفاده از order_id_int
    
    verified_phone = request.session.pop('verified_patient_phone', None)

    # Generate a unique order ID for this specific payment attempt
    unique_order_id = int(f"{appointment.id}{int(time.time())}")
    appointment.payment_order_id = unique_order_id
    appointment.save()

    from zeep import Client
    
    client = Client('https://bpm.shaparak.ir/pgwchannel/services/pgw?wsdl')
    
    terminal_id = settings.BEH_PARDAKHT_TERMINAL_ID
    user_name = settings.BEH_PARDAKHT_USERNAME
    user_password = settings.BEH_PARDAKHT_PASSWORD
    order_id = unique_order_id # ⬅️ استفاده از متغیر ایمن شده
    amount = int(appointment.doctor.visit_fee)
    local_date = datetime.datetime.now().strftime('%Y%m%d')
    local_time = datetime.datetime.now().strftime('%H%M%S')
    additional_data = f'Appointment for {appointment.patient_name}'
    callback_url = request.build_absolute_uri(reverse('booking:verify_payment')).replace("http://", "https://")
    payer_id = 0
    
    try:
        result = client.service.bpPayRequest(
            terminalId=terminal_id,
            userName=user_name,
            userPassword=user_password,
            orderId=order_id,
            amount=amount,
            localDate=local_date,
            localTime=local_time,
            additionalData=additional_data,
            callBackUrl=callback_url,
            payerId=payer_id
        )
        
        # ⭐️ خطوط ۴۰-۵۸: اصلاح حیاتی برای مدیریت خطای unpack
        if ',' in result:
            res_code, ref_id = result.split(',')
            if res_code == '0' and ref_id:
                context = {
                    'ref_id': ref_id,
                    'post_url': 'https://bpm.shaparak.ir/pgwchannel/startpay.mellat',
                    'appointment': appointment,
                    'payment_amount': amount,
                    'page_title': 'صفحه پرداخت',
                    'error_message': None,
                    'verified_phone': verified_phone
                }
                return render(request, 'booking/payment_page.html', context)
            else:
                error_message = MELLAT_BANK_ERRORS.get(res_code, f"خطای نامشخص از بانک: {res_code}")
        else:
            # پاسخ فقط کد خطا است
            res_code = result
            error_message = MELLAT_BANK_ERRORS.get(res_code, f"خطای نامشخص از بانک: {res_code}")
            
    except Exception as e:
        error_message = f"خطا در برقراری ارتباط با درگاه پرداخت: {e}"

    context = {
        'appointment': appointment,
        'payment_amount': amount,
        'page_title': 'صفحه پرداخت',
        'error_message': error_message
    }
    return render(request, 'booking/payment_page.html', context)

@csrf_exempt
def verify_payment(request):
    res_code = request.POST.get('ResCode')
    # 🟢 خطوط ۷-۸: تغییر نام متغیرهای دریافتی برای تمایز با نسخه عددی
    sale_order_id_str = request.POST.get('SaleOrderId') or request.POST.get('saleOrderId')
    sale_reference_id_str = request.POST.get('SaleReferenceId') or request.POST.get('saleReferenceId')

    payment_successful = False
    message = ''

    # 1. Check if the initial transaction was successful at the bank's end.
    if res_code != '0':
        message = MELLAT_BANK_ERRORS.get(res_code, f"تراکنش ناموفق بود. کد خطا: {res_code}")
        return render(request, 'booking/payment_result.html', {
            'payment_successful': False, 'message': message, 'page_title': 'نتیجه پرداخت'
        })

    # 2. If successful, proceed to verify and settle.
    # 🟢 خطوط ۲۶-۲۹: تبدیل امن به عدد صحیح
    try:
        sale_order_id_int = int(sale_order_id_str)
        sale_reference_id_int = int(sale_reference_id_str)
    except (ValueError, TypeError):
        message = "خطا: شناسه تراکنش نامعتبر است."
        return render(request, 'booking/payment_result.html', {
            'payment_successful': False, 'message': message, 'page_title': 'نتیجه پرداخت'
        })

    try:
        from zeep import Client
        client = Client('https://bpm.shaparak.ir/pgwchannel/services/pgw?wsdl')

        terminal_id = settings.BEH_PARDAKHT_TERMINAL_ID
        user_name = settings.BEH_PARDAKHT_USERNAME
        user_password = settings.BEH_PARDAKHT_PASSWORD
        
        # ⭐️ خطوط ۳۹-۴۱: استفاده از نسخه‌های عددی برای متد zeep
        common_params = {
            'terminalId': terminal_id, 'userName': user_name, 'userPassword': user_password,
            'orderId': sale_order_id_int, 'saleOrderId': sale_order_id_int, 'saleReferenceId': sale_reference_id_int
        }

        verify_result = str(client.service.bpVerifyRequest(**common_params))
        if verify_result == '0':
         settle_result = str(client.service.bpSettleRequest(**common_params))
        if settle_result == '0':
            appointment = get_object_or_404(Appointment, payment_order_id=sale_order_id_int)
            
            # استفاده از تابع مشترک برای تکمیل نوبت و ارسال پیامک
            success, message = complete_appointment_with_sms(appointment)
            
            if success:
                login(request, appointment.patient)
                request.session.save()
                messages.success(request, "پرداخت با موفقیت انجام شد و نوبت شما ثبت گردید.")
                return redirect('booking:patient_dashboard')
            else:
                messages.warning(request, f"نوبت ثبت شد اما {message}")
                return redirect('booking:patient_dashboard')
        else:
            # 6. Verify failed, reverse the transaction.
            message = f"خطا در تایید پرداخت: {MELLAT_BANK_ERRORS.get(verify_result, verify_result)}"
            reversal_result = str(client.service.bpReversalRequest(**common_params))
            if reversal_result == '0':
                message += " (مبلغ با موفقیت به حساب شما بازگردانده شد)."
            else:
                message += f" (خطا در بازگشت وجه: {MELLAT_BANK_ERRORS.get(reversal_result, reversal_result)})."

    except Exception as e:
        message = f"خطا در ارتباط با وب سرویس به پرداخت: {e}. لطفاً با پشتیبانی تماس بگیرید."

    return render(request, 'booking/payment_result.html', {
        'payment_successful': payment_successful, 'message': message, 'page_title': 'نتیجه پرداخت'
    })

def complete_appointment_with_sms(appointment, update_fields=None):
    """
    تکمیل نوبت و ارسال پیامک تایید
    
    Args:
        appointment: شیء Appointment
        update_fields: دیکشنری فیلدهایی که باید به‌روزرسانی شوند
    
    Returns:
        tuple: (success, message)
    """
    try:
        # به‌روزرسانی فیلدهای نوبت
        if update_fields:
            for field, value in update_fields.items():
                setattr(appointment, field, value)
        
        # تغییر وضعیت به تکمیل شده (در صورت نیاز)
        if appointment.status != 2:
            appointment.status = 2
        
        appointment.save()
        
        # ارسال پیامک
        sms_success, sms_message = send_appointment_sms(appointment)
        
        if not sms_success:
            logging.warning(f"Appointment {appointment.id} completed but SMS failed: {sms_message}")
        
        return True, "نوبت با موفقیت ثبت شد" + (f" (پیامک ارسال نشد: {sms_message})" if not sms_success else "")
        
    except Exception as e:
        logging.error(f"Error completing appointment {appointment.id}: {e}")
        return False, f"خطا در ثبت نوبت: {e}"
    
def send_appointment_sms(appointment):
    """
    ارسال پیامک تایید نوبت به بیمار
    
    Args:
        appointment: شیء Appointment (نوبت)
    
    Returns:
        tuple: (success, message) - وضعیت و پیام نتیجه
    """
    try:
        # تنظیم منطقه زمانی تهران
        tehran_tz = pytz.timezone('Asia/Tehran')
        appointment_datetime_local = appointment.appointment_datetime.astimezone(tehran_tz)
        jalali_datetime = jdatetime.datetime.fromgregorian(datetime=appointment_datetime_local)
        formatted_time = jalali_datetime.strftime('%Y/%m/%d ساعت %H:%M')
        
        # اطلاعات مورد نیاز برای پیامک
        patient_name = appointment.patient_name
        doctor_name = appointment.doctor.user.get_full_name()
        address = appointment.doctor.address
        phone = appointment.doctor.phone_number
        
        # ساخت متن پیامک (با کاما جدا می‌شود برای الگوی پیامکی)
        pattern_values = f"{patient_name},{doctor_name},{formatted_time},{address},{phone}"
        
        # تنظیمات API پیامک
        AMOOT_SMS_API_TOKEN = settings.AMOOT_SMS_API_TOKEN
        AMOOT_SMS_API_URL = settings.AMOOT_SMS_API_URL
        
        payload = {
            'token': AMOOT_SMS_API_TOKEN,
            'Mobile': appointment.patient_phone,
            'PatternCodeID': 4161,  # الگوی پیامک تایید نوبت
            'PatternValues': pattern_values,
        }
        
        response = requests.post(AMOOT_SMS_API_URL, data=payload, timeout=10)
        
        if response.status_code == 200:
            logging.info(f"SMS sent successfully for appointment {appointment.id}")
            return True, "پیامک با موفقیت ارسال شد"
        else:
            logging.warning(f"SMS send failed for appointment {appointment.id}: {response.text}")
            return False, f"خطا در ارسال پیامک: {response.text}"
            
    except requests.exceptions.RequestException as e:
        logging.error(f"خطا در ارسال پیامک برای نوبت {appointment.id}: {e}")
        return False, f"خطا در ارتباط با سرویس پیامک: {e}"
    except Exception as e:
        logging.error(f"خطای پیش‌بینی نشده در ارسال پیامک برای نوبت {appointment.id}: {e}")
        return False, f"خطای سیستمی: {e}"



def initiate_payment(request, appointment_id):
    """
    شروع فرآیند پرداخت و هدایت به درگاه
    """
    appointment = get_object_or_404(Appointment, pk=appointment_id)

    # ذخیره appointment_id در session
    request.session['pending_appointment_id'] = appointment_id

    return redirect('booking:payment_page')

def confirm_payment(request):
    """
    پردازش پرداخت شبیه‌سازی شده و نهایی کردن نوبت با استفاده از session.
    """
    pending_appointment_id = request.session.get('pending_appointment_id')
    if not pending_appointment_id:
        return redirect('booking:doctor_list')

    appointment = get_object_or_404(Appointment, pk=pending_appointment_id)
    appointment.status = 1
    appointment.save()

    # Clear the session variable after successful booking
    del request.session['pending_appointment_id']

    context = {
        'appointment': appointment,
        'page_title': 'نوبت شما با موفقیت ثبت شد'
    }
    return render(request, 'booking/confirmation_page.html', context)

from django.contrib.auth import login, logout
from django.http import JsonResponse
from django.forms import modelformset_factory
from .forms import AppointmentUpdateForm, DailyExpenseForm, DoctorRegistrationForm, UserUpdateForm, DoctorProfileUpdateForm, SecretarySignUpForm
from .models import DailyExpense
from django.db.models import Count

@login_required
def secretary_panel(request, date=None):
    """
    پنل مدیریت منشی (داشبورد).
    """
    doctor_profile = _get_doctor_profile(request.user)
    if not doctor_profile:
        return redirect('booking:doctor_list')

    current_date = datetime.date.today()
    if date:
        try:
            current_date = datetime.datetime.strptime(date, '%Y-%m-%d').date()
        except ValueError:
            pass


    end_date = current_date + datetime.timedelta(days=45)
    availabilities = doctor_profile.availabilities.filter(is_active=True)

    # Optimize appointment counting
    booked_appointments = Appointment.objects.filter(
        doctor=doctor_profile,
        appointment_datetime__date__range=[current_date, end_date],
        status__in=[1, 2, 4]
    ).values('appointment_datetime__date').annotate(count=Count('id'))

    booked_counts = {item['appointment_datetime__date']: item['count'] for item in booked_appointments}

    # Get future available days for manual booking
    future_days_info = []
    for i in range(0, 46):  # From today for the next 45 days
        future_date = current_date + datetime.timedelta(days=i)
        daily_availabilities = availabilities.filter(day_of_week=future_date.weekday())
        if daily_availabilities.exists():
            total_capacity = sum(da.visit_count for da in daily_availabilities)
            day_info = {'date': future_date, 'booked_percentage': 0}

            if total_capacity > 0:
                booked_count = booked_counts.get(future_date, 0)
                booked_percentage = (booked_count / total_capacity) * 100
                #------------تعطیلات
                current_jalali_date = jdatetime.date.fromgregorian(date=future_date)
                jalali_string = current_jalali_date.strftime("%Y/%m/%d")  # تاریخ با فرمت 1405/01/13
                parts = jalali_string.replace('-', '/').split('/')
                month = int(parts[1])  # فقط ماه
                day = int(parts[2])    # فقط روز
                is_holiday, occasion = Holiday.is_holiday(month,day)
                if is_holiday: booked_percentage=100  # روز تعطیل رو قرمز نشون بده  
                #--------------------------------------------------------
                day_info['booked_percentage'] = booked_percentage
            future_days_info.append(day_info)

    context = {
        'today': current_date,
        'future_days': future_days_info,
        'page_title': 'تقویم نوبت‌دهی دستی توسط منشی'
    }

    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return render(request, 'booking/secretary_panel_content.html', context)
    return render(request, 'booking/secretary_panel.html', context)


from .models import InsuranceFee

@login_required
def patient_list(request):
    """
    نمایش لیست تمام بیماران با قابلیت جستجو.
    """
    doctor_profile = _get_doctor_profile(request.user)
    if not doctor_profile:
        return redirect('booking:doctor_list')

    queryset = Appointment.objects.filter(
        doctor=doctor_profile, status__in=[1, 2,4]
    ).order_by('-appointment_datetime')

    query = request.GET.get('q')
    if query:
        queryset = queryset.filter(
            Q(patient_name__icontains=query) |
            Q(patient_national_id__icontains=query) |
            Q(patient_phone__icontains=query) |
            Q(service_description__icontains=query)
        )

    context = {
        'appointments': queryset,
        'page_title': 'لیست تمام بیماران',
        'search_query': query or ''
    }
    return render(request, 'booking/patient_list.html', context)


@login_required
@login_required
def daily_patients(request, date=None):
    """
    نمایش و مدیریت لیست بیماران امروز.
    """
    doctor_profile = _get_doctor_profile(request.user)
    if not doctor_profile:
        return redirect('booking:doctor_list')

    if date:
        try:
            current_date = datetime.datetime.strptime(date, '%Y-%m-%d').date()
        except ValueError:
            current_date = datetime.date.today()
    else:
        current_date = datetime.date.today()

    can_edit = request.user.user_type == 'DOCTOR' or current_date >= datetime.date.today()
    is_doctor = request.user.user_type == 'DOCTOR'

    AppointmentFormSet = modelformset_factory(Appointment, form=AppointmentUpdateForm, extra=0)

    queryset = Appointment.objects.filter(
        doctor=doctor_profile, 
        appointment_datetime__date=current_date, 
        status__in=[1, 2, 4]
    ).order_by('appointment_datetime')

    if request.method == 'POST':
        if not can_edit:
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                return JsonResponse({'success': False, 'errors': 'Unauthorized'}, status=403)
            return redirect('booking:daily_patients', date=date)

        # گرفتن داده‌های POST و تمیز کردن مبلغ
        post_data = request.POST.copy()
        for key in post_data:
            if 'visit_fee_paid' in key:
                value = post_data[key]
                if value:
                    # حذف کاما از مبلغ
                    cleaned_value = value.replace(',', '').replace(' ', '')
                    post_data[key] = cleaned_value
        
        formset = AppointmentFormSet(post_data, queryset=queryset)
        
        if formset.is_valid():
            appointments = formset.save(commit=False)
            for appointment in appointments:
                if not is_doctor:
                    original_appointment = Appointment.objects.get(id=appointment.id)
                    appointment.problem_description = original_appointment.problem_description
                
                appointment.save()

                if appointment.visit_fee_paid is not None:
                    InsuranceFee.objects.update_or_create(
                        doctor=doctor_profile,
                        insurance_type=appointment.insurance_type,
                        defaults={'fee': appointment.visit_fee_paid}
                    )

            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                return JsonResponse({'success': True})
            return redirect('booking:daily_patients', date=date)
        else:
            print("Formset errors:", formset.errors)
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                return JsonResponse({'success': False, 'errors': formset.errors})
    
    else:  # GET request
        insurance_fees = {
            fee.insurance_type: fee.fee
            for fee in InsuranceFee.objects.filter(doctor=doctor_profile)
        }
        
        # ابتدا history را به صورت جداگانه محاسبه می‌کنیم
        appointments_with_history = []
        for appointment in queryset:
            if not appointment.visit_fee_paid:
                appointment.visit_fee_paid = insurance_fees.get(appointment.insurance_type)
            
            # دریافت تاریخچه فقط برای پزشک
            if is_doctor and appointment.patient_national_id:
                history_qs = Appointment.objects.filter(
                    patient_national_id=appointment.patient_national_id,
                    appointment_datetime__lt=appointment.appointment_datetime,
                    status=2
                ).exclude(
                    id=appointment.id
                ).order_by('-appointment_datetime').select_related('doctor__user')[:10]
                
                history_list = []
                for item in history_qs:
                    doctor_name = f"{item.doctor.user.first_name} {item.doctor.user.last_name}".strip()
                    doctor_name = doctor_name if doctor_name else 'پزشک دیگر'
                    
                    # تبدیل تاریخ به شمسی
                    try:
                        if hasattr(item, 'appointment_datetime') and item.appointment_datetime:
                            jalali_date = jdatetime.datetime.fromgregorian(datetime=item.appointment_datetime)
                            date_str = jalali_date.strftime('%Y/%m/%d')
                            time_str = item.appointment_datetime.strftime('%H:%M')
                        else:
                            date_str = ''
                            time_str = ''
                    except:
                        date_str = ''
                        time_str = ''
                    
                    history_list.append({
                        'appointment_datetime': item.appointment_datetime,
                        'date': date_str,
                        'time': time_str,
                        'problem_description': item.problem_description,
                        'doctor_name': doctor_name,
                    })
                
                appointment.history = history_list
            else:
                appointment.history = []
            
            appointments_with_history.append(appointment)
        
        # ایجاد فرم‌ست با queryset اصلی
        formset = AppointmentFormSet(queryset=queryset)
        
        # اضافه کردن history به فرم‌ها
        for form, appointment in zip(formset, appointments_with_history):
            form.instance.history = appointment.history
        
        # برای منشی، فیلد problem_description را حذف کن
        if not is_doctor:
            for form in formset:
                if 'problem_description' in form.fields:
                    del form.fields['problem_description']
        
        if not can_edit:
            for form in formset:
                if 'insurance_type' in form.fields:
                    form.fields['insurance_type'].widget.attrs['disabled'] = True
                if 'visit_fee_paid' in form.fields:
                    form.fields['visit_fee_paid'].widget.attrs['disabled'] = True
                if 'service_description' in form.fields:
                    form.fields['service_description'].widget.attrs['disabled'] = True
                if 'payment_method' in form.fields:
                    form.fields['payment_method'].widget.attrs['disabled'] = True

    context = {
        'formset': formset,
        'today': current_date,
        'page_title': 'لیست بیماران امروز',
        'can_edit': can_edit,
        'is_doctor': is_doctor,
    }

    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return render(request, 'booking/daily_patients_content.html', context)
    return render(request, 'booking/daily_patients.html', context)

@login_required
def secretary_payments(request, date=None):
    """
    نمایش و ثبت هزینه‌های روزانه منشی.
    """
    doctor_profile = _get_doctor_profile(request.user)
    if not doctor_profile:
        return redirect('booking:doctor_list')

    if date:
        try:
            current_date = datetime.datetime.strptime(date, '%Y-%m-%d').date()
        except ValueError:
            current_date = datetime.date.today()
    else:
        current_date = datetime.date.today()

    can_edit = request.user.user_type == 'DOCTOR' or current_date >= datetime.date.today()

    if request.method == 'POST':
        if not can_edit:
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                return JsonResponse({'success': False, 'errors': 'Unauthorized'}, status=403)
            return redirect('booking:secretary_payments', date=date)

        expense_form = DailyExpenseForm(request.POST)
        if expense_form.is_valid():
            expense = expense_form.save(commit=False)
            expense.doctor = doctor_profile
            expense.date = current_date
            expense.save()
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                return JsonResponse({
                    'success': True,
                    'description': expense.description,
                    'amount': expense.amount
                })
            return redirect('booking:secretary_payments', date=date)
        elif request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({'success': False, 'errors': expense_form.errors})

    expense_form = DailyExpenseForm()
    daily_expenses = DailyExpense.objects.filter(doctor=doctor_profile, date=current_date)

    # Calculate previous day's balance
    yesterday = current_date - datetime.timedelta(days=1)
    previous_cash_income = Appointment.objects.filter(
        doctor=doctor_profile,
        appointment_datetime__date__lte=yesterday,
        payment_method=2,  # نقدی
        visit_fee_paid__isnull=False
    ).aggregate(total=Sum('visit_fee_paid'))['total'] or 0
    previous_expenses_and_payments = DailyExpense.objects.filter(
        doctor=doctor_profile,
        date__lte=yesterday
    ).aggregate(total=Sum('amount'))['total'] or 0
    previous_day_balance = previous_cash_income - previous_expenses_and_payments

  # Calculate today's cash income
    todays_cash_income = Appointment.objects.filter(
        doctor=doctor_profile,
        appointment_datetime__date=current_date,
        payment_method=2,  # نقدی
        visit_fee_paid__isnull=False
    ).aggregate(total=Sum('visit_fee_paid'))['total'] or 0

    # Calculate current secretary cash box balance
    total_cash_income_lte = Appointment.objects.filter(
        doctor=doctor_profile,
        appointment_datetime__date__lte=current_date,
        payment_method=2,  # نقدی
        visit_fee_paid__isnull=False
    ).aggregate(total=Sum('visit_fee_paid'))['total'] or 0

    total_expenses_and_payments = DailyExpense.objects.filter(
        doctor=doctor_profile,
        date__lte=current_date
    ).aggregate(total=Sum('amount'))['total'] or 0

    cash_box_balance = total_cash_income_lte - total_expenses_and_payments

    context = {
        'expense_form': expense_form,
        'daily_expenses': daily_expenses,
        'today': current_date,
        'page_title': 'پرداخت‌های منشی',
        'cash_box_balance': cash_box_balance,
        'previous_day_balance': previous_day_balance,
        'todays_cash_income':todays_cash_income,
        'can_edit': can_edit,
    }

    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return render(request, 'booking/secretary_payments_content.html', context)
    return render(request, 'booking/secretary_payments.html', context)


@login_required
def manage_day(request, date):
    """
    صفحه مدیریت روزانه برای منشی، شامل ثبت نوبت، مسدود کردن و فعال‌سازی نوبت‌ها.
    """
    doctor_profile = _get_doctor_profile(request.user)
    if not doctor_profile:
        return redirect('booking:doctor_list')

    try:
        # The date comes from the URL in Jalali format. Replace '/' with '-' to support both formats.
        normalized_date = date.replace('/', '-')
        jalali_date = jdatetime.datetime.strptime(normalized_date, '%Y-%m-%d').date()
        target_date = jalali_date.togregorian()
    except ValueError:
        return redirect('booking:secretary_panel')

    jalali_day_names = ["شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه"]
    persian_weekday = jalali_day_names[jalali_date.weekday()]

    # --- Logic to calculate and display all time slots ---
    all_slots = []
    booked_datetimes = list(Appointment.objects.filter(
        doctor=doctor_profile,
        appointment_datetime__date=target_date,
        status__in=[1, 2, 4]
    ).values_list('appointment_datetime', flat=True))

    time_slot_exceptions = TimeSlotException.objects.filter(
        doctor=doctor_profile,
        datetime_slot__date=target_date
    )

    canceled_slots = list(time_slot_exceptions.filter(is_cancellation=True).values_list('datetime_slot', flat=True))
    added_slots = list(time_slot_exceptions.filter(is_cancellation=False).values_list('datetime_slot', flat=True))

    availabilities = DoctorAvailability.objects.filter(
        doctor=doctor_profile,
        day_of_week=target_date.weekday(),
        is_active=True
    )

    for avail in availabilities:
        duration = (datetime.datetime.combine(target_date, avail.end_time) - datetime.datetime.combine(target_date, avail.start_time))
        if avail.visit_count > 0:
            interval = duration / avail.visit_count
            current_time_naive = datetime.datetime.combine(target_date, avail.start_time)
            for i in range(avail.visit_count):
                current_time_aware = timezone.make_aware(current_time_naive)
                status = 'available'
                if current_time_aware in booked_datetimes:
                    status = 'booked'
                elif current_time_aware in canceled_slots:
                    status = 'canceled'

                all_slots.append({'time': current_time_aware, 'status': status})
                current_time_naive += interval

    for added_slot in added_slots:
        if added_slot not in booked_datetimes and added_slot not in canceled_slots:
            all_slots.append({'time': added_slot, 'status': 'available'})

    # Handle POST requests for booking, blocking, or unblocking slots
    if request.method == 'POST':
        action = request.POST.get('action')
        slot_iso = request.POST.get('selected_slot')

        if action and slot_iso:
            slot_datetime = datetime.datetime.fromisoformat(slot_iso)

            if action == 'block':
                TimeSlotException.objects.get_or_create(
                    doctor=doctor_profile,
                    datetime_slot=slot_datetime
                )
                return redirect('booking:manage_day', date=date)

            elif action == 'unblock':
                TimeSlotException.objects.filter(
                    doctor=doctor_profile,
                    datetime_slot=slot_datetime
                ).delete()
                return redirect('booking:manage_day', date=date)

            elif action == 'book':
                form = AppointmentBookingForm(request.POST)
                if form.is_valid():
                    with transaction.atomic():
                        # Find or create a patient user
                        patient_user, created = User.objects.get_or_create(
                            username=form.cleaned_data['patient_phone'],
                            defaults={
                                'first_name': form.cleaned_data['patient_name'],
                                'user_type': 'PATIENT'
                            }
                        )
                        # Create the appointment
                        appointment = form.save(commit=False)
                        appointment.doctor = doctor_profile
                        appointment.patient = patient_user
                        appointment.appointment_datetime = slot_datetime
                        #تکمیل
                        appointment.status = 2
                        appointment.save()
                        # ارسال پیامک تایید نوبت
                        send_appointment_sms(appointment)  # ارسال بدون توقف فرآیند
                        messages.success(request, "نوبت با موفقیت ثبت و پیامک برای بیمار ارسال شد.")
                        return redirect('booking:manage_day', date=date)
                        
                # If form is invalid, we will fall through and re-render the page with errors

        elif action == 'add_slot':
            last_slot_time = datetime.time(8, 50) # Default start time if no slots exist
            if all_slots:
                last_slot_time = max(s['time'] for s in all_slots).time()

            new_slot_datetime_naive = datetime.datetime.combine(target_date, last_slot_time) + datetime.timedelta(minutes=10)
            new_slot_datetime_aware = timezone.make_aware(new_slot_datetime_naive)

            TimeSlotException.objects.create(
                doctor=doctor_profile,
                datetime_slot=new_slot_datetime_aware,
                is_cancellation=False # This is an addition, not a cancellation
            )
            return redirect('booking:manage_day', date=date)

    # If the request was a failed POST for booking, use that form, otherwise create a new one
    if request.method == 'POST' and 'form' in locals():
        booking_form = form
    else:
        booking_form = AppointmentBookingForm()

    context = {
        'doctor': doctor_profile,
        'date': target_date,
        'jalali_date_str': date,
        'all_slots': sorted(all_slots, key=lambda x: x['time']),
        'form': booking_form,
        'has_availability': bool(availabilities),
        'page_title': f'مدیریت نوبت‌های روز {jalali_date.strftime("%A")} {jalali_date.strftime("%Y/%m/%d")}'    
    }
    return render(request, 'booking/manage_day.html', context)


def doctor_signup(request):
    if request.method == 'POST':
        form = DoctorRegistrationForm(request.POST, request.FILES)
        if form.is_valid():
            user = form.save(commit=False)
            user.is_active = False
            user.save()

            DoctorProfile.objects.create(
                user=user,
                specialty=form.cleaned_data.get('specialty'),
                address=form.cleaned_data.get('address'),
                phone_number=form.cleaned_data.get('phone_number'),
                mobile_number=form.cleaned_data.get('mobile_number'),
                photo=form.cleaned_data.get('photo'),
                biography=form.cleaned_data.get('biography')
            )

            try:
                AMOOT_SMS_API_TOKEN = settings.AMOOT_SMS_API_TOKEN
                AMOOT_SMS_API_URL = settings.AMOOT_SMS_API_URL
                otp_code = str(random.randint(10000, 99999))
                pattern_values = f"{otp_code},{otp_code}"
                # ✅ کلید صحیح برای نشست
                request.session['new_user_id'] = user.id
                request.session['otp_code'] = otp_code

                mob_number = form.cleaned_data.get('mobile_number')
                payload = {
                    'token': AMOOT_SMS_API_TOKEN,
                    'Mobile': mob_number,
                    'PatternCodeID': 5151,
                    'PatternValues': pattern_values,
                }
                requests.post(AMOOT_SMS_API_URL, data=payload)
                return redirect('booking:verify_doctor_signup')
            except requests.exceptions.RequestException as e:
                user.delete()
                form.add_error(None, "خطا در ارسال کد تایید. لطفاً مجدداً تلاش کنید.")
    else:
        form = DoctorRegistrationForm()

    return render(request, 'booking/signup.html', {'form': form, 'page_title': 'ثبت نام پزشک'})

def verify_doctor_signup(request):
    new_user_id = request.session.get('new_user_id')
    if not new_user_id:
        # هدایت به صفحه ثبت‌نامه با namespace صحیح
        return redirect('booking:signup')

    try:
        user = User.objects.get(pk=new_user_id)
    except User.DoesNotExist:
        return redirect('booking:signup')

    if request.method == 'POST':
        otp_from_user = request.POST.get('otp')
        otp_from_session = request.session.get('otp_code')

        if otp_from_user == otp_from_session:
            user.is_active = True
            user.save()

            # پاکسازی نشست
            request.session.pop('new_user_id', None)
            request.session.pop('otp_code', None)

            login(request, user)
            return redirect('booking:doctor_dashboard')
        else:
            error = 'کد وارد شده صحیح نمی‌باشد.'
            return render(request, 'booking/verify_doctor_signup.html', {'error': error})

    return render(request, 'booking/verify_doctor_signup.html', {'page_title': 'تأیید ثبت نام پزشک'})

@login_required
@doctor_required
def edit_profile(request):
    doctor_profile = request.user.doctor_profile

    if request.method == 'POST':
        user_form = UserUpdateForm(request.POST, instance=request.user)
        profile_form = DoctorProfileUpdateForm(request.POST, request.FILES, instance=doctor_profile)

        if user_form.is_valid() and profile_form.is_valid():
            user_form.save()
            profile_form.save()
            return redirect('booking:edit_profile') # Redirect back to the same page to show success
    else:
        user_form = UserUpdateForm(instance=request.user)
        profile_form = DoctorProfileUpdateForm(instance=doctor_profile)

    context = {
        'user_form': user_form,
        'profile_form': profile_form,
        'page_title': 'ویرایش پروفایل'
    }
    return render(request, 'booking/edit_profile.html', context)

from django.db.models import Sum, Q, Count, Avg

# ... (other code)

@login_required
def edit_expense(request, pk):
    """
    ویرایش یک هزینه یا پرداخت ثبت شده.
    """
    doctor_profile = _get_doctor_profile(request.user)
    if not doctor_profile:
        return redirect('booking:doctor_list')

    expense = get_object_or_404(DailyExpense, pk=pk, doctor=doctor_profile)

    if request.user.user_type == 'SECRETARY' and expense.date < datetime.date.today():
        return redirect('booking:secretary_payments')

    if request.method == 'POST':
        form = DailyExpenseForm(request.POST, instance=expense)
        if form.is_valid():
            form.save()
            # Redirect to the secretary_payments page for the date of the expense
            return redirect(reverse('booking:secretary_payments', kwargs={'date': expense.date.strftime('%Y-%m-%d')}))
    else:
        form = DailyExpenseForm(instance=expense)

    context = {
        'form': form,
        'page_title': 'ویرایش هزینه/پرداخت',
        'expense_date': expense.date
    }
    return render(request, 'booking/edit_expense.html', context)

@login_required
def delete_expense(request, pk):
    """
    حذف یک هزینه یا پرداخت ثبت شده.
    """
    doctor_profile = _get_doctor_profile(request.user)
    if not doctor_profile:
        return redirect('booking:doctor_list')

    expense = get_object_or_404(DailyExpense, pk=pk, doctor=doctor_profile)

    if request.user.user_type == 'SECRETARY' and expense.date < datetime.date.today():
        return redirect('booking:secretary_payments')

    expense_date_str = expense.date.strftime('%Y-%m-%d')

    if request.method == 'POST':
        expense.delete()
        return redirect(reverse('booking:secretary_payments', kwargs={'date': expense_date_str}))

    context = {
        'expense': expense,
        'page_title': 'تایید حذف',
        'cancel_url': reverse('booking:secretary_payments', kwargs={'date': expense_date_str})
    }
    return render(request, 'booking/delete_expense_confirm.html', context)


from .decorators import doctor_required

@login_required
def financial_report(request, period='daily', date=None):
    doctor_profile = _get_doctor_profile(request.user)
    if not doctor_profile:
        return redirect('booking:doctor_list')

    if request.user.user_type == 'SECRETARY' and period in ['monthly', 'yearly']:
        return redirect('booking:doctor_dashboard')

    # Determine the date range based on the period
    if date:
        try:
            current_date = datetime.datetime.strptime(date, '%Y-%m-%d').date()
        except ValueError:
            current_date = datetime.date.today()
    else:
        current_date = datetime.date.today()

    jalali_today = jdatetime.date.fromgregorian(date=current_date)
    end_date = current_date
    page_title = 'گزارش مالی'

    if period == 'daily':
        start_date = current_date
        page_title = 'گزارش مالی روزانه'
    elif period == 'monthly':
        start_date = jdatetime.date(jalali_today.year, jalali_today.month, 1).togregorian()
        page_title = f'گزارش مالی ماهانه ({jalali_today.strftime("%B %Y")})'
    elif period == 'yearly':
        start_date = jdatetime.date(jalali_today.year, 1, 1).togregorian()
        page_title = f'گزارش مالی سالانه ({jalali_today.strftime("%Y")})'
    else: # Default to daily if period is invalid
        period = 'daily'
        start_date = current_date
        page_title = 'گزارش مالی روزانه'


    # --- Calculations for the selected period ---

    all_appointments_in_period = Appointment.objects.filter(
        doctor=doctor_profile,
        appointment_datetime__date__range=[start_date, end_date]
    )
    valid_payment_methods = [1, 2, 3,4]
    appointments_in_period = all_appointments_in_period.filter(
    visit_fee_paid__isnull=False,
    status=2,
    payment_method__in=valid_payment_methods
    )
    expenses_in_period_queryset = DailyExpense.objects.filter(
        doctor=doctor_profile,
        date__range=[start_date, end_date]
    )
    total_income = appointments_in_period.aggregate(total=Sum('visit_fee_paid'))['total'] or 0
    income_by_payment_method_values = appointments_in_period.values('payment_method').annotate(total=Sum('visit_fee_paid'))
    income_by_payment_method_dict = {
        dict(Appointment.PAYMENT_METHOD_CHOICES).get(item['payment_method'], 'نامشخص'): item['total']
        for item in income_by_payment_method_values
    }
    income_by_insurance_values = appointments_in_period.values('insurance_type').annotate(total=Sum('visit_fee_paid'), count=Count('id'))
    income_by_insurance_data = {
        dict(Appointment.INSURANCE_CHOICES).get(item['insurance_type'], 'نامشخص'): {
            'total': item['total'],
            'count': item['count']
        }
        for item in income_by_insurance_values
    }
    total_period_entries = expenses_in_period_queryset.aggregate(total=Sum('amount'))['total'] or 0
    total_expenses = abs(sum(item.amount for item in expenses_in_period_queryset if item.amount > 0))
    total_payments_received = sum(item.amount for item in expenses_in_period_queryset if item.amount < 0)
    net_income = total_income - total_period_entries

    # --- Secretary Cash Box Calculation (Cumulative up to end_date) ---
    # This calculation should always be cumulative up to the selected date.
    total_cash_income = Appointment.objects.filter(
        doctor=doctor_profile,
        appointment_datetime__date__lte=end_date,
        payment_method=2,  # نقدی
        visit_fee_paid__isnull=False
    ).aggregate(total=Sum('visit_fee_paid'))['total'] or 0

    total_expenses_and_payments = DailyExpense.objects.filter(
        doctor=doctor_profile,
        date__lte=end_date
    ).aggregate(total=Sum('amount'))['total'] or 0

    cash_box_balance = total_cash_income - total_expenses_and_payments

    if request.method == 'POST' and 'settle_up' in request.POST:
        if cash_box_balance != 0:
            DailyExpense.objects.create(
                doctor=doctor_profile,
                date=current_date, # Settle on the current day
                description="تسویه صندوق منشی",
                amount=cash_box_balance
            )
            # Redirect to prevent form resubmission
            return redirect('booking:financial_report', period=period, date=current_date.strftime('%Y-%m-%d'))

    total_booked_count = all_appointments_in_period.exclude(status=3).count()
    total_visited_count = appointments_in_period.count()

    context = {
        'today': current_date, # 'today' is used for navigation, so keep it
        'period': period,
        'start_date': start_date,
        'end_date': end_date,
        'page_title': page_title,
        'total_income': total_income,
        'income_by_payment_method': income_by_payment_method_dict,
        'income_by_insurance': income_by_insurance_data,
        'todays_expenses_queryset': expenses_in_period_queryset, # Renaming this might be good, but let's keep it for now to avoid breaking the template
        'total_expenses': total_expenses,
        'total_payments_received': total_payments_received,
        'net_income': net_income,
        'cash_box_balance': cash_box_balance,
        'total_booked_count': total_booked_count,
        'total_visited_count': total_visited_count,
    }

    if period in ['monthly', 'yearly']:
        grouped_expenses = expenses_in_period_queryset.filter(amount__gt=0).values('description').annotate(
            total=Sum('amount'),
            count=Count('id'),
            average=Avg('amount')
        ).order_by('-total')
        grouped_payments = expenses_in_period_queryset.filter(amount__lt=0).values('description').annotate(
            total=Sum('amount'),
            count=Count('id'),
            average=Avg('amount')
        ).order_by('total')
        context['grouped_expenses'] = grouped_expenses
        context['grouped_payments'] = grouped_payments

    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return render(request, 'booking/financial_report_content.html', context)
    return render(request, 'booking/financial_report.html', context)

@login_required
@doctor_required
def expense_balance_report(request):
    """
    گزارش تراز هزینه سالانه.
    """
    if request.user.user_type == 'DOCTOR':
        doctor_profile = request.user.doctor_profile
    elif request.user.user_type == 'SECRETARY':
        doctor_profile = request.user.doctor
    else:
        return redirect('booking:doctor_list')
    end_date = datetime.date.today()
    jalali_today = jdatetime.date.fromgregorian(date=end_date)
    start_of_year = jdatetime.date(jalali_today.year, 1, 1).togregorian()
    start_date = start_of_year

    expenses = DailyExpense.objects.filter(
        doctor=doctor_profile,
        date__range=[start_date, end_date],
        amount__gt=0  # Only include expenses, not payments received
    ).values('description').annotate(
        count=Count('id'),
        total_amount=Sum('amount'),
        average_amount=Avg('amount')
    ).order_by('-total_amount')

    total_expense_sum = sum(item['total_amount'] for item in expenses)

    context = {
        'expenses': expenses,
        'start_date': start_date,
        'end_date': end_date,
        'total_expense_sum': total_expense_sum,
        'page_title': f'خلاصه صورت هزینه های مطب از تاریخ {jdatetime.date.fromgregorian(date=start_date).strftime("%Y/%m/%d")} تا تاریخ {jdatetime.date.fromgregorian(date=end_date).strftime("%Y/%m/%d")}'
    }

    return render(request, 'booking/expense_balance_report.html', context)

@login_required
def expense_item_details(request, description):
    """
    نمایش لیست جزئیات یک هزینه خاص.
    """
    if not request.user.user_type == 'DOCTOR':
        return redirect('booking:doctor_list')

    doctor_profile = request.user.doctor_profile
    end_date = datetime.date.today()
    jalali_today = jdatetime.date.fromgregorian(date=end_date)
    start_of_year = jdatetime.date(jalali_today.year, 1, 1).togregorian()
    start_date = start_of_year

    expenses = DailyExpense.objects.filter(
        doctor=doctor_profile,
        description=description,
        date__range=[start_date, end_date],
        amount__gt=0
    ).order_by('date')

    context = {
        'expenses': expenses,
        'description': description,
        'start_date': start_date,
        'end_date': end_date,
        'page_title': f'لیست هزینه ها ({description}) از تاریخ {jdatetime.date.fromgregorian(date=start_date).strftime("%Y/%m/%d")} تا تاریخ {jdatetime.date.fromgregorian(date=end_date).strftime("%Y/%m/%d")}'
    }

    return render(request, 'booking/expense_item_details.html', context)


def accounting_guide(request):
    """
    Displays the accounting guide page.
    """
    return render(request, 'booking/accounting_guide.html')


def secretary_signup(request):
    if request.method == 'POST':
        form = SecretarySignUpForm(request.POST)
        if form.is_valid():
            user = form.save(commit=False)
            user.is_active = False  # Deactivate account until verification
            user.save()

            try:
                AMOOT_SMS_API_TOKEN=settings.AMOOT_SMS_API_TOKEN
                AMOOT_SMS_API_URL=settings.AMOOT_SMS_API_URL
                otp_code = str(random.randint(10000, 99999))
                pattern_values = f"{otp_code},{otp_code}"
                request.session['otp_code'] = otp_code
                request.session['new_user_id'] = user.id
                doctor_mobile_number = user.doctor.mobile_number
                payload = {
                       'token': AMOOT_SMS_API_TOKEN,
                       'Mobile': doctor_mobile_number,
                       'PatternCodeID':5151, # Assuming this is a generic OTP pattern
                       'PatternValues': pattern_values,
                    }
                requests.post(AMOOT_SMS_API_URL,data=payload)
                return redirect('booking:verify_secretary_signup')
            except requests.exceptions.RequestException as e:
                user.delete()
                form.add_error(None, "خطا در ارسال کد تایید. لطفاً مجدداً تلاش کنید.")
    else:
        form = SecretarySignUpForm()

    return render(request, 'booking/secretary_signup.html', {'form': form, 'page_title': 'ثبت نام منشی'})


def verify_secretary_signup(request):
    new_user_id = request.session.get('new_user_id')
    if not new_user_id:
        return redirect('booking:secretary_signup')

    try:
        user = User.objects.get(pk=new_user_id)
    except User.DoesNotExist:
        return redirect('booking:secretary_signup')

    if request.method == 'POST':
        otp_from_user = request.POST.get('otp')
        otp_from_session = request.session.get('otp_code')

        if otp_from_user == otp_from_session:
            user.is_active = True
            user.save()

            del request.session['new_user_id']
            del request.session['otp_code']

            login(request, user)
            return redirect('booking:doctor_dashboard')
        else:
            error = 'کد وارد شده صحیح نمی‌باشد.'
            return render(request, 'booking/verify_secretary_signup.html', {'error': error})

    return render(request, 'booking/verify_secretary_signup.html', {'page_title': 'تأیید ثبت نام منشی'})


@login_required
def export_patients_to_excel(request):
    """
    Export patient list to Excel.
    """
    if not request.user.user_type == 'DOCTOR':
        return redirect('booking:doctor_list')

    doctor_profile = request.user.doctor_profile
    queryset = Appointment.objects.filter(
        doctor=doctor_profile, status=1
    ).order_by('-appointment_datetime')

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = 'attachment; filename=patients.xlsx'

    workbook = openpyxl.Workbook()
    worksheet = workbook.active
    worksheet.title = 'Patients'

    columns = [
        'نام بیمار',
        'کد ملی',
        'شماره همراه',
        'نوع بیمه',
        'زمان نوبت',
        'شرح خدمات',
    ]
    row_num = 1

    for col_num, column_title in enumerate(columns, 1):
        cell = worksheet.cell(row=row_num, column=col_num)
        cell.value = column_title

    for appointment in queryset:
        row_num += 1
        row = [
            appointment.patient_name,
            appointment.patient_national_id,
            appointment.patient_phone,
            appointment.get_insurance_type_display(),
            appointment.appointment_datetime.strftime('%Y-%m-%d %H:%M'),
            appointment.service_description,
        ]
        for col_num, cell_value in enumerate(row, 1):
            cell = worksheet.cell(row=row_num, column=col_num)
            cell.value = cell_value

    workbook.save(response)
    return response


@login_required
def get_appointment_slots_api(request):
    """API برای دریافت نوبت‌های جایگزین (برای AJAX)"""
    import json
    
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            appointment_id = data.get('appointment_id')
            
            if not appointment_id:
                return JsonResponse({'success': False, 'message': 'شناسه نوبت ارسال نشده است'})
            
            appointment = get_object_or_404(Appointment, id=appointment_id)
            doctor_profile = appointment.doctor
            
            # بررسی دسترسی
            user_doctor = _get_doctor_profile(request.user)
            if user_doctor != doctor_profile:
                return JsonResponse({'success': False, 'message': 'دسترسی ندارید'})
            
            # دریافت نوبت‌های جایگزین
            slots = get_alternative_slots(doctor_profile, appointment)
            
            # تبدیل به فرمت مناسب برای JSON
            slots_data = []
            for slot in slots:
                slots_data.append({
                    'id': slot.get('id'),
                    'datetime': slot.get('datetime').isoformat() if slot.get('datetime') else None,
                    'display': slot.get('display'),
                    'is_current': slot.get('is_current', False)
                })
            
            return JsonResponse({'success': True, 'slots': slots_data})
            
        except json.JSONDecodeError:
            return JsonResponse({'success': False, 'message': 'داده ارسالی نامعتبر است'})
        except Exception as e:
            return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})
    
    return JsonResponse({'success': False, 'message': 'فقط درخواست POST پشتیبانی می‌شود'})

@login_required
def reservation_list(request):
    """
    Displays a list of all future reserved appointments for the doctor/secretary.
    """
    doctor_profile = _get_doctor_profile(request.user)
    if not doctor_profile:
        return redirect('booking:doctor_list')

    today = datetime.date.today()
    reservations_qs = Appointment.objects.filter(
        doctor=doctor_profile,
        status__in=[1, 2, 4],
        appointment_datetime__gte=today
    ).order_by('appointment_datetime')

    # گروه‌بندی بر اساس تاریخ
    from itertools import groupby
    from operator import attrgetter
    
    colors = ["#E0FFFF", "#FFFACD", "#FFE4E1", "#F0FFF0", "#F0F8FF", "#E6E6FA", "#FAFAD2"]
    grouped_reservations = []
    
    # اضافه کردن ویژگی date به هر reservation
    reservations_list = []
    for r in reservations_qs:
        r.date = r.appointment_datetime.date()
        reservations_list.append(r)
    
    # گروه‌بندی
    for i, (date, group) in enumerate(groupby(reservations_list, key=attrgetter('date'))):
        group_list = list(group)
        color = colors[i % len(colors)]
        grouped_reservations.append({
            'date': date,
            'reservations': group_list,
            'color': color
        })

    context = {
        'grouped_reservations': grouped_reservations,
        'page_title': 'لیست رزروها',
    }
    return render(request, 'booking/reservation_list.html', context)

def get_available_times_for_doctor(doctor_profile):
    """دریافت نوبت‌های خالی پزشک برای روزهای آینده"""
    today = datetime.date.today()
    end_date = today + datetime.timedelta(days=30)  # 30 روز آینده
    
    # منطق دریافت نوبت‌های خالی شما
    available_slots = []
    # ... کد دریافت نوبت‌های خالی
    
    return available_slots

def get_alternative_slots(doctor_profile, appointment):
    """دریافت نوبت‌های جایگزین برای یک نوبت مشخص"""
    alternative_slots = []
     
    # نوبت جاری (با تاریخ شمسی)
   
   
    tehran_tz = pytz.timezone('Asia/Tehran')
    current_jalali = jdatetime.datetime.fromgregorian(datetime=appointment.appointment_datetime.astimezone(tehran_tz))
    current_display = f"{current_jalali.strftime('%Y/%m/%d - %H:%M')} (نوبت جاری)"
    
    current_slot = {
        'id': appointment.id,
        'datetime': appointment.appointment_datetime,
        'display': current_display,
        'is_current': True,
        'jalali_date': current_jalali.strftime('%Y/%m/%d'),
        'time': appointment.appointment_datetime.strftime('%H:%M')
    }
    alternative_slots.append(current_slot)
    
    # دریافت نوبت‌های خالی دیگر
    available_slots = get_doctor_available_slots(doctor_profile, appointment)
    alternative_slots.extend(available_slots)
    
    return alternative_slots

def get_doctor_available_slots(doctor_profile, current_appointment):
    """دریافت نوبت‌های خالی پزشک برای روزهای آینده"""
    available_slots = []
    today = datetime.date.today()
    end_date = today + datetime.timedelta(days=30)  # 30 روز آینده
    
    # 1. دریافت نوبت‌های منقضی شده
    now = timezone.now()
    expired_pending = Appointment.objects.filter(
        doctor=doctor_profile,
        status=4,
        created_at__lt=now - datetime.timedelta(minutes=20),
        appointment_datetime__date__gte=today,
        appointment_datetime__date__lte=end_date
    ).exclude(id=current_appointment.id).select_related('doctor')
    
    for slot in expired_pending:
        jalali_date = jdatetime.datetime.fromgregorian(datetime=slot.appointment_datetime)
        weekday_name = ['شنبه', 'یکشنبه', 'دوشنبه', 'سه‌شنبه', 'چهارشنبه', 'پنجشنبه', 'جمعه'][jalali_date.weekday()]
        display = f"{weekday_name} {jalali_date.strftime('%Y/%m/%d - %H:%M')} (قابل رزرو مجدد)"
        available_slots.append({
            'id': slot.id,
            'datetime': slot.appointment_datetime,
            'display': display,
            'is_current': False
        })
    
    # 2. دریافت نوبت‌های خالی آینده از ساعات کاری
    # دریافت تمام نوبت‌های رزرو شده در 30 روز آینده
    booked_slots = set(Appointment.objects.filter(
        doctor=doctor_profile,
        appointment_datetime__date__gte=today,
        appointment_datetime__date__lte=end_date,
        status__in=[1, 2, 4]  # رزرو شده، تکمیل شده، در انتظار
    ).values_list('appointment_datetime', flat=True))
    
    # دریافت ساعات کاری پزشک
    availabilities = DoctorAvailability.objects.filter(
        doctor=doctor_profile,
        is_active=True
    )
    
    # ایجاد دیکشنری از روزهای کاری
    avail_by_weekday = {}
    for avail in availabilities:
        if avail.day_of_week not in avail_by_weekday:
            avail_by_weekday[avail.day_of_week] = []
        avail_by_weekday[avail.day_of_week].append(avail)
    
    # تولید اسلات‌های خالی
    weekdays_persian = ['شنبه', 'یکشنبه', 'دوشنبه', 'سه‌شنبه', 'چهارشنبه', 'پنجشنبه', 'جمعه']
    
    for day_offset in range(1, 31):  # از فردا تا 30 روز آینده
        target_date = today + datetime.timedelta(days=day_offset)
        weekday_num = target_date.weekday()
        
        if weekday_num not in avail_by_weekday:
            continue
        
        for avail in avail_by_weekday[weekday_num]:
            # محاسبه تعداد اسلات‌ها
            start_dt = datetime.datetime.combine(target_date, avail.start_time)
            end_dt = datetime.datetime.combine(target_date, avail.end_time)
            duration = end_dt - start_dt
            
            if avail.visit_count <= 0:
                continue
            
            interval = duration / avail.visit_count
            current_time_naive = start_dt
            
            for i in range(avail.visit_count):
                current_time_aware = timezone.make_aware(current_time_naive)
                
                # بررسی اینکه اسلت خالی است و در آینده است و با نوبت فعلی تفاوت دارد
                if (current_time_aware not in booked_slots and 
                    current_time_aware > timezone.now() and
                    current_time_aware.date() != current_appointment.appointment_datetime.date()):
                    
                    jalali_date = jdatetime.datetime.fromgregorian(datetime=current_time_aware)
                    weekday_name = weekdays_persian[jalali_date.weekday()]
                    display = f"{weekday_name} {jalali_date.strftime('%Y/%m/%d - %H:%M')} (نوبت خالی)"
                    
                    available_slots.append({
                        'id': None,
                        'datetime': current_time_aware,
                        'display': display,
                        'is_current': False
                    })
                
                current_time_naive += interval
    
    # حذف تکراری‌ها و مرتب‌سازی بر اساس زمان
    seen_datetimes = set()
    unique_slots = []
    for slot in sorted(available_slots, key=lambda x: x['datetime']):
        dt_key = slot['datetime'].isoformat()
        if dt_key not in seen_datetimes:
            seen_datetimes.add(dt_key)
            unique_slots.append(slot)
    
    return unique_slots[:20]  # حداکثر 20 نوبت

from django.views.decorators.http import require_POST

@login_required
def change_appointment_slot(request):
    """تغییر زمان نوبت بیمار"""
    import json
    
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'درخواست نامعتبر'})
    
    try:
        data = json.loads(request.body)
        appointment_id = data.get('appointment_id')
        new_slot_value = data.get('new_slot_id') or data.get('new_slot_datetime')
        
        if not appointment_id:
            return JsonResponse({'success': False, 'message': 'اطلاعات ناقص است'})
        
        # دریافت نوبت فعلی
        current_appointment = get_object_or_404(Appointment, id=appointment_id)
        doctor_profile = current_appointment.doctor
        
        # بررسی دسترسی
        user_doctor = _get_doctor_profile(request.user)
        if user_doctor != doctor_profile:
            return JsonResponse({'success': False, 'message': 'شما دسترسی به این نوبت ندارید'})
        
        # تعیین نوع مقدار دریافتی (id عددی یا datetime)
        new_datetime = None
        
        # اگر مقدار عددی است (id نوبت منقضی شده)
        if new_slot_value and str(new_slot_value).isdigit():
            try:
                # این یک id است - نوبت منقضی شده
                expired_appointment = Appointment.objects.get(id=int(new_slot_value))
                new_datetime = expired_appointment.appointment_datetime
            except Appointment.DoesNotExist:
                return JsonResponse({'success': False, 'message': 'نوبت منقضی شده یافت نشد'})
        else:
            # این یک datetime است - نوبت خالی جدید
            try:
                # حذف کاراکترهای اضافی و تبدیل
                clean_datetime = new_slot_value.replace('❌', '').replace('خطأ:', '').strip()
                new_datetime = datetime.datetime.fromisoformat(clean_datetime)
            except Exception as e:
                return JsonResponse({'success': False, 'message': f'فرمت زمان نامعتبر: {str(e)}'})
        
        if not new_datetime:
            return JsonResponse({'success': False, 'message': 'نوبت جدید مشخص نشده است'})
        
        if new_datetime == current_appointment.appointment_datetime:
            return JsonResponse({'success': True, 'message': 'نوبت بدون تغییر باقی ماند'})
        
        if new_datetime < timezone.now():
            return JsonResponse({'success': False, 'message': 'نوبت جدید در گذشته است'})
        
        with transaction.atomic():
            # بررسی نوبت جدید
            existing = Appointment.objects.filter(
                doctor=doctor_profile,
                appointment_datetime=new_datetime,
                status__in=[1, 2]
            ).exclude(id=current_appointment.id).exists()
            
            if existing:
                return JsonResponse({'success': False, 'message': 'نوبت انتخاب شده قبلاً رزرو شده است'})
            
            # ذخیره اطلاعات بیمار
            patient_data = {
                'patient': current_appointment.patient,
                'patient_name': current_appointment.patient_name,
                'patient_phone': current_appointment.patient_phone,
                'patient_national_id': current_appointment.patient_national_id,
                'insurance_type': current_appointment.insurance_type,
                'service_description': current_appointment.service_description,
                'visit_fee_paid': current_appointment.visit_fee_paid,
                'payment_method': current_appointment.payment_method,
            }
            
            # ایجاد نوبت جدید
            new_appointment = Appointment.objects.create(
                doctor=doctor_profile,
                appointment_datetime=new_datetime,
                status=2,
                created_at=timezone.now(),
                **patient_data
            )
            
            # لغو نوبت قبلی
            current_appointment.status = 3
            current_appointment.cancel_reason = f"تغییر زمان توسط پزشک به {new_datetime.strftime('%Y/%m/%d %H:%M')}"
            current_appointment.save()
            # ارسال پیامک تایید نوبت جدید
            sms_success, sms_message = send_appointment_sms(new_appointment)
            jalali_new = jdatetime.datetime.fromgregorian(datetime=new_datetime)
            jalali_old = jdatetime.datetime.fromgregorian(datetime=current_appointment.appointment_datetime)
            
            return JsonResponse({
                'success': True, 
                'message': f'نوبت از {jalali_old.strftime("%Y/%m/%d ساعت %H:%M")} به {jalali_new.strftime("%Y/%m/%d ساعت %H:%M")} تغییر یافت',
                'new_appointment_id': new_appointment.id
            })
            
    except Exception as e:
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})

@login_required
@require_POST
def cancel_reservation(request, pk):
    """
    Cancels a reservation.
    """
    doctor_profile = _get_doctor_profile(request.user)
    if not doctor_profile:
        return redirect('booking:doctor_list')

    reservation = get_object_or_404(Appointment, pk=pk, doctor=doctor_profile)
    reservation.delete()

    return redirect('booking:reservation_list')


from django.contrib.auth import login, logout

def patient_dashboard_entry(request):
    """
    Entry point for patient dashboard.
    This page will have JS to check localStorage and redirect.
    """
    return render(request, 'booking/patient_dashboard_entry.html')

def patient_login(request):
    """
    Handles patient login by sending an OTP to their mobile number.
    """
    if request.method == 'POST':
        mobile_number = request.POST.get('mobile_number', '').strip()
        if not (mobile_number.isdigit() and len(mobile_number) == 11 and mobile_number.startswith('09')):
             return render(request, 'booking/patient_login.html', {'error': 'شماره همراه نامعتبر است. باید 11 رقم باشد و با 09 شروع شود.'})

        # --- OTP & SMS Sending Logic ---
        try:
            AMOOT_SMS_API_TOKEN = settings.AMOOT_SMS_API_TOKEN
            AMOOT_SMS_API_URL = settings.AMOOT_SMS_API_URL
            otp_code = str(random.randint(10000, 99999))
            pattern_values = f"{otp_code},{otp_code}"
            request.session['otp_code'] = otp_code
            request.session['mobile_number_login'] = mobile_number
            request.session.set_expiry(300) # 5 minutes expiry for OTP
            payload = {
                'token': AMOOT_SMS_API_TOKEN,
                'Mobile': mobile_number,
                'PatternCodeID': 5151,
                'PatternValues': pattern_values,
            }
            response = requests.post(AMOOT_SMS_API_URL, data=payload)
            return redirect('booking:verify_patient_login')

        except requests.exceptions.RequestException as e:
            print("خطا در ارسال پیامک:", e)
            return render(request, 'booking/patient_login.html', {'error': 'سیستم قادر به ارسال پیامک نمیباشد. لطفا با پشتیبانی تماس بگیرید.'})

    return render(request, 'booking/patient_login.html')

def verify_patient_login(request):
    """
    Verifies the OTP sent to the patient's mobile number and logs them in.
    """
    mobile_number = request.session.get('mobile_number_login')
    if not mobile_number:
        messages.error(request, 'اعتبار سنجی شما به پایان رسیده است. لطفا مجددا تلاش کنید.')
        return redirect('booking:patient_login')

    if request.method == 'POST':
        otp_from_user = request.POST.get('otp')
        otp_from_session = request.session.get('otp_code_login')

        if otp_from_user == otp_from_session:
            patient_user, created = User.objects.get_or_create(
                username=mobile_number,
                defaults={'user_type': 'PATIENT'}
            )
            login(request, patient_user)
            request.session.save()
            # Store the phone number for the dashboard to pick up
            request.session['verified_patient_phone'] = mobile_number

            for key in ['otp_code_login', 'mobile_number_login']:
                if key in request.session:
                    del request.session[key]

            messages.success(request, 'شما با موفقیت وارد شدید.')
            return redirect('booking:patient_dashboard')
        else:
            return render(request, 'booking/verify_patient_login.html', {'error': 'کد وارد شده صحیح نمی‌باشد.', 'mobile_number': mobile_number})

    return render(request, 'booking/verify_patient_login.html', {'mobile_number': mobile_number})

def patient_logout(request):
    """
    Logs the patient out.
    """
    logout(request)
    #messages.success(request, 'شما با موفقیت خارج شدید.')
    return redirect('booking:patient_login')


@login_required
def patient_dashboard(request):
    """
    Displays the patient's dashboard with their appointments.
    Allows patients to cancel their future appointments.
    """
    if request.user.user_type != 'PATIENT':
        return redirect('booking:doctor_list')
    appointments = []
    review_form = ReviewForm()  # Initialize the form

    if hasattr(request.user, 'user_type') and request.user.user_type == 'PATIENT':
        if request.method == 'POST':
            if 'appointment_id' in request.POST and 'rating' not in request.POST:
                appointment_id = request.POST.get('appointment_id')
                appointment_to_cancel = get_object_or_404(Appointment, pk=appointment_id, patient=request.user)
                if appointment_to_cancel.appointment_datetime.date() >= datetime.date.today():
                    appointment_to_cancel.status = 3
                    appointment_to_cancel.save()
                    messages.success(request, 'نوبت شما با موفقیت لغو شد.')
                else:
                    messages.error(request, 'شما نمی‌توانید نوبت‌های گذشته را لغو کنید.')
                return redirect('booking:patient_dashboard')

            elif 'appointment_id_review' in request.POST:
                review_form = ReviewForm(request.POST)  # Populate with POST data
                if review_form.is_valid():
                    appointment_id = request.POST.get('appointment_id_review')
                    appointment = get_object_or_404(Appointment, pk=appointment_id, patient=request.user)
                    review = review_form.save(commit=False)
                    review.appointment = appointment
                    review.save()
                    messages.success(request, 'نظر شما با موفقیت ثبت شد.')
                    return redirect('booking:patient_dashboard')
                # If form is invalid, execution continues and renders the page
                # with the populated, invalid form instance.

        appointments = Appointment.objects.filter(patient=request.user).select_related('doctor__user', 'doctor__specialty', 'review').order_by('-appointment_datetime')

    verified_phone = request.session.pop('verified_patient_phone', None)

    context = {
        'appointments': appointments,
        'page_title': 'نوبت‌های من',
        'today': datetime.date.today(),
        'verified_phone': verified_phone,
        'review_form': review_form, # This now contains the invalid form if submission failed
    }
    return render(request, 'booking/patient_dashboard.html', context)






from django.contrib.auth.views import LoginView
from django.shortcuts import redirect
from django.urls import reverse
from .forms import PasswordResetRequestForm, PasswordResetVerifyForm

def password_reset_request(request):
    if request.method == 'POST':
        form = PasswordResetRequestForm(request.POST)
        if form.is_valid():
            mobile_number = form.cleaned_data['mobile_number']
            try:
                doctor_profile = DoctorProfile.objects.get(mobile_number=mobile_number)
                user = doctor_profile.user

                AMOOT_SMS_API_TOKEN = settings.AMOOT_SMS_API_TOKEN
                AMOOT_SMS_API_URL = settings.AMOOT_SMS_API_URL
                otp_code = str(random.randint(10000, 99999))
                pattern_values = f"{otp_code},{otp_code}"
                request.session['otp_code'] = otp_code
                request.session['reset_user_id'] = user.id
                request.session.set_expiry(300)
                print(mobile_number)
                payload = {
                    'token': AMOOT_SMS_API_TOKEN,
                    'Mobile': mobile_number,
                    'PatternCodeID': 5151,
                    'PatternValues': pattern_values,
                }
                requests.post(AMOOT_SMS_API_URL, data=payload)

                return redirect('booking:password_reset_verify')

            except DoctorProfile.DoesNotExist:
                form.add_error('mobile_number', 'پزشکی با این شماره همراه یافت نشد.')
            except requests.exceptions.RequestException as e:
                form.add_error(None, f"خطا در ارسال پیامک: {e}")

    else:
        form = PasswordResetRequestForm()

    return render(request, 'booking/password_reset_request.html', {'form': form, 'page_title': 'فراموشی رمز عبور'})


def password_reset_verify(request):
    reset_user_id = request.session.get('reset_user_id')
    if not reset_user_id:
        messages.error(request, 'اعتبار سنجی شما به پایان رسیده است. لطفا مجددا تلاش کنید.')
        return redirect('booking:password_reset_request')

    try:
        user = User.objects.get(pk=reset_user_id)
    except User.DoesNotExist:
        messages.error(request, 'کاربر مورد نظر یافت نشد.')
        return redirect('booking:password_reset_request')

    if request.method == 'POST':
        form = PasswordResetVerifyForm(request.POST)
        if form.is_valid():
            otp_from_user = form.cleaned_data.get('otp')
            otp_from_session = request.session.get('otp_code_reset')

            if otp_from_user == otp_from_session:
                new_password = form.cleaned_data.get('new_password1')
                user.set_password(new_password)
                user.save()

                for key in ['otp_code_reset', 'reset_user_id']:
                    if key in request.session:
                        del request.session[key]

                messages.success(request, 'رمز عبور شما با موفقیت تغییر کرد.')
                return redirect('booking:password_reset_complete')
            else:
                form.add_error('otp', 'کد وارد شده صحیح نمی‌باشد.')
    else:
        form = PasswordResetVerifyForm()

    return render(request, 'booking/password_reset_verify.html', {'form': form, 'page_title': 'تایید و تغییر رمز عبور'})


def password_reset_complete(request):
    return render(request, 'booking/password_reset_complete.html', {'page_title': 'تغییر رمز موفقیت‌آمیز'})


def help_guide(request):
    return render(request, 'booking/help_guide.html')


class CustomLoginView(LoginView):
    template_name = 'booking/login.html'

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.user.user_type == 'PATIENT':
            logout(request)
        return super().dispatch(request, *args, **kwargs)

    def get_success_url(self):
        user = self.request.user
        if user.is_authenticated:
            if user.user_type == 'DOCTOR':
                doctor_profile = getattr(user, 'doctor_profile', None)
                if doctor_profile and doctor_profile.financial_settings_completed:
                    return reverse('booking:daily_patients')
                else:
                    return reverse('booking:doctor_dashboard')
            elif user.user_type == 'SECRETARY':
                return reverse('booking:daily_patients')
            elif user.user_type == 'PATIENT':
                return reverse('booking:patient_dashboard')
        return reverse('booking:doctor_list')

@login_required
def export_expenses_to_excel(request):
    """
    Export expense balance report to Excel.
    """
    if not request.user.user_type == 'DOCTOR':
        return redirect('booking:doctor_list')

    doctor_profile = request.user.doctor_profile
    end_date = datetime.date.today()
    jalali_today = jdatetime.date.fromgregorian(date=end_date)
    start_of_year = jdatetime.date(jalali_today.year, 1, 1).togregorian()
    start_date = start_of_year

    expenses = DailyExpense.objects.filter(
        doctor=doctor_profile,
        date__range=[start_date, end_date],
        amount__gt=0
    ).values('description').annotate(
        count=Count('id'),
        total_amount=Sum('amount'),
        average_amount=Avg('amount')
    ).order_by('-total_amount')

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = 'attachment; filename=expenses.xlsx'

    workbook = openpyxl.Workbook()
    worksheet = workbook.active
    worksheet.title = 'Expenses'

    columns = [
        'شرح',
        'تعداد',
        'مجموع',
        'میانگین',
    ]
    row_num = 1

    for col_num, column_title in enumerate(columns, 1):
        cell = worksheet.cell(row=row_num, column=col_num)
        cell.value = column_title

    for expense in expenses:
        row_num += 1
        row = [
            expense['description'],
            expense['count'],
            expense['total_amount'],
            expense['average_amount'],
        ]
        for col_num, cell_value in enumerate(row, 1):
            cell = worksheet.cell(row=row_num, column=col_num)
            cell.value = cell_value

    workbook.save(response)
    return response

# حذف نوبت های رزو و پرداخت نشده  بیش از یک ساعت
from datetime import timedelta 
from django.views.decorators.http import require_http_methods

@login_required
@require_http_methods(["POST"])
def clean_expired_appointments_ajax(request):
    try:
        one_hour_ago = timezone.now() - timedelta(hours=1)
        
        expired = Appointment.objects.filter(
            status__in=[1, 4],  # 1=رزرو شده, 4=در انتظار پرداخت
            created_at__lte=one_hour_ago
        )
        
        # گرفتن لیست نوبت‌های در حال حذف
        expired_list = []
        for appointment in expired:
            # تبدیل تاریخ میلادی به شمسی
            jalali_date = jdatetime.datetime.fromgregorian(datetime=appointment.appointment_datetime)
            jalali_date_str = jalali_date.strftime('%Y/%m/%d')
            # نام روز هفته به فارسی
            weekdays = ['شنبه', 'یکشنبه', 'دوشنبه', 'سه‌شنبه', 'چهارشنبه', 'پنجشنبه', 'جمعه']
            weekday_name = weekdays[jalali_date.weekday()]
            
            expired_list.append(
                f"{appointment.patient_name} - {weekday_name} {jalali_date_str} ساعت {appointment.appointment_datetime.strftime('%H:%M')}"
            )
        
        count = expired.count()
        
        if count > 0:
            # نمایش پیام با جزئیات
            #details = "\n".join(expired_list)
            message = f"تعداد {count} نوبت منقضی شده زیر حذف شدند:\n\n"
            
            expired.delete()
            
            return JsonResponse({
                'success': True,
                'count': count,
                'message': message,
                'details': expired_list
            })
        else:
            return JsonResponse({
                'success': False,
                'count': 0,
                'message': 'هیچ نوبت منقضی شده‌ای وجود ندارد.'
            })
    except Exception as e:
        return JsonResponse({
            'success': False,
            'message': f'خطا: {str(e)}'
        }, status=500)


@login_required
def reservations_by_date(request):
    """API برای دریافت نوبت‌های یک روز خاص"""
    from django.template.loader import render_to_string
    
    date_str = request.GET.get('date')
    if not date_str:
        return JsonResponse({'error': 'تاریخ مشخص نشده است'}, status=400)
    
    try:
        target_date = datetime.datetime.strptime(date_str, '%Y-%m-%d').date()
    except ValueError:
        return JsonResponse({'error': 'فرمت تاریخ نامعتبر است'}, status=400)
    
    doctor_profile = _get_doctor_profile(request.user)
    if not doctor_profile:
        return JsonResponse({'error': 'دسترسی ندارید'}, status=403)
    
    reservations = Appointment.objects.filter(
        doctor=doctor_profile,
        status__in=[1, 2, 4],
        appointment_datetime__date=target_date
    ).order_by('appointment_datetime')
    
    colors = ["#E0FFFF", "#FFFACD", "#FFE4E1", "#F0FFF0", "#F0F8FF", "#E6E6FA", "#FAFAD2"]
    color = colors[abs(hash(str(target_date))) % len(colors)]
    
    html = render_to_string('booking/reservation_table_partial.html', {
        'reservations': reservations,
        'date': target_date,
        'color': color,
    }, request=request)
    
    return HttpResponse(html)


@login_required
def get_appointment_slots_batch(request):

    """API برای دریافت نوبت‌های جایگزین به صورت دسته‌جمعی"""
    import json
    
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'درخواست نامعتبر'})
    
    try:
        data = json.loads(request.body)
        appointment_ids = data.get('appointment_ids', [])
        
        if not appointment_ids:
            return JsonResponse({'success': False, 'message': 'شناسه نوبت ارسال نشده است'})
        
        result = {}
        
        for appointment_id in appointment_ids:
            try:
                appointment = Appointment.objects.get(id=appointment_id)
                doctor_profile = appointment.doctor
                
                # بررسی دسترسی
                user_doctor = _get_doctor_profile(request.user)
                if user_doctor != doctor_profile:
                    result[appointment_id] = {'success': False, 'message': 'دسترسی ندارید', 'slots': []}
                    continue
                
                # دریافت نوبت‌های جایگزین
                slots = get_alternative_slots(doctor_profile, appointment)
                
                slots_data = []
                for slot in slots:
                    slots_data.append({
                        'id': slot.get('id'),
                        'datetime': slot.get('datetime').isoformat() if slot.get('datetime') else None,
                        'display': slot.get('display'),
                        'is_current': slot.get('is_current', False)
                    })
                
                result[appointment_id] = {'success': True, 'slots': slots_data}
                
            except Appointment.DoesNotExist:
                result[appointment_id] = {'success': False, 'message': 'نوبت یافت نشد', 'slots': []}
            except Exception as e:
                result[appointment_id] = {'success': False, 'message': str(e), 'slots': []}
        
        return JsonResponse({'success': True, 'data': result})
        
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'message': 'داده ارسالی نامعتبر است'})
    except Exception as e:
        return JsonResponse({'success': False, 'message': str(e)})
    
    
@login_required
@require_http_methods(["POST"])
def cancel_appointment_api(request, appointment_id):
    """
    API برای لغو نوبت بدون رفرش صفحه (AJAX)
    این تابع نوبت را به جای حذف، لغو می‌کند و وضعیت آن را به 3 (لغو شده) تغییر می‌دهد
    بدون ارسال پیامک
    """
    try:
        # دریافت نوبت
        appointment = get_object_or_404(Appointment, id=appointment_id)
        
        # دریافت پروفایل پزشک کاربر جاری
        doctor_profile = _get_doctor_profile(request.user)
        
        # بررسی دسترسی کاربر
        if not doctor_profile:
            return JsonResponse({
                'success': False, 
                'message': 'شما دسترسی به این نوبت ندارید'
            }, status=403)
        
        # بررسی اینکه نوبت متعلق به پزشک کاربر باشد
        if appointment.doctor != doctor_profile:
            return JsonResponse({
                'success': False, 
                'message': 'شما دسترسی به این نوبت ندارید'
            }, status=403)
        
        # بررسی اینکه نوبت قابل لغو است (آینده باشد)
        now = timezone.now()
        if appointment.appointment_datetime < now:
            return JsonResponse({
                'success': False, 
                'message': 'نوبت‌های گذشته قابل لغو نیستند'
            }, status=400)
        
        # بررسی اینکه نوبت قبلاً لغو نشده باشد
        if appointment.status == 3:
            return JsonResponse({
                'success': False, 
                'message': 'این نوبت قبلاً لغو شده است'
            }, status=400)
        
        with transaction.atomic():
            # تغییر وضعیت نوبت به لغو شده (3)
            appointment.status = 3
            appointment.cancel_reason = f"لغو شده توسط {request.user.get_full_name()} در تاریخ {timezone.now().strftime('%Y/%m/%d %H:%M')}"
            appointment.save()
            
            # تبدیل تاریخ به شمسی برای پیام بازگشتی
            jalali_datetime = jdatetime.datetime.fromgregorian(datetime=appointment.appointment_datetime)
            jalali_date_str = jalali_datetime.strftime('%Y/%m/%d')
            weekdays = ['شنبه', 'یکشنبه', 'دوشنبه', 'سه‌شنبه', 'چهارشنبه', 'پنجشنبه', 'جمعه']
            weekday_name = weekdays[jalali_datetime.weekday()]
            
            return JsonResponse({
                'success': True,
                'message': f'نوبت {weekday_name} {jalali_date_str} ساعت {appointment.appointment_datetime.strftime("%H:%M")} با موفقیت لغو شد',
                'appointment_id': appointment.id,
                'patient_name': appointment.patient_name,
                'appointment_datetime': appointment.appointment_datetime.isoformat()
            })
            
    except Appointment.DoesNotExist:
        return JsonResponse({
            'success': False, 
            'message': 'نوبت مورد نظر یافت نشد'
        }, status=404)
    except Exception as e:
        logging.error(f"خطا در لغو نوبت {appointment_id}: {e}")
        return JsonResponse({
            'success': False, 
            'message': f'خطا در لغو نوبت: {str(e)}'
        }, status=500)
    
def send_daily_report_to_doctor(doctor_profile, target_date):
    """
    ارسال گزارش روزانه ویزیت به پزشک با قالب ۱۱ متغیره
    """
    try:
        # تبدیل تاریخ به شمسی
        jalali_date = jdatetime.date.fromgregorian(date=target_date)
        formatted_date = jalali_date.strftime('%Y/%m/%d')
        
        # دریافت نوبت‌های تکمیل شده در آن روز
        appointments = Appointment.objects.filter(
            doctor=doctor_profile,
            appointment_datetime__date=target_date,
            status=2  # تکمیل شده
        )
        
        if appointments.count() == 0:
            return False, "در این تاریخ ویزیتی وجود نداشته است"
        
        # --- محاسبه آمار ---
        total_visits = appointments.count()          # تعداد کل نوبت‌های رزرو شده (تکمیل شده)
        total_patients = sum(1 for app in appointments if app.payment_method in [1,2,3,4])    # تعداد بیماران ویزیت شده
        # متغیرهای مربوط به روش‌های پرداخت
        card_reader_count = 0
        card_reader_total = 0
        card_to_card_count = 0
        card_to_card_total = 0
        cash_count = 0
        cash_total = 0
        
        for app in appointments:
            if app.visit_fee_paid:
                fee = int(app.visit_fee_paid)
                if app.payment_method == 1:      # کارتخوان
                    card_reader_count += 1
                    card_reader_total += fee
                elif app.payment_method == 2:    # نقدی
                    cash_count += 1
                    cash_total += fee
                elif app.payment_method == 3:    # کارت به کارت
                    card_to_card_count += 1
                    card_to_card_total += fee
                # روش رایگان (4) را در نظر نمی‌گیریم
        
        total_collected = card_reader_total + card_to_card_total + cash_total
        
        # --- آماده‌سازی مقادیر با فرمت هزارگان با استفاده از '/' به جای کاما ---
        def format_number(value):
            if value is None:
                return "۰"
            # تبدیل به رشته با جداکننده هزارگان (کاما) سپس جایگزینی کاما با '/'
            return f"{value:,}".replace(',', '/')  # مثال: 9/200/000
        
        # مقداردهی به ترتیب متغیرهای الگو
        pattern_values = (
            doctor_profile.user.get_full_name(),          # %codea%
            formatted_date,                               # %codeb%
            total_patients,                               # %codec%
            total_visits,                                 # %coded%
            card_reader_count,                            # %codee%
            format_number(card_reader_total),             # %codef%  (مثل 9/200/000)
            card_to_card_count,                           # %codeg%
            format_number(card_to_card_total),            # %codeh%
            cash_count,                                   # %codei%
            format_number(cash_total),                    # %codej%
            format_number(total_collected),               # %codek%
        )
        
        # تبدیل تاپل به رشته با کاما (حالا داخل اعداد کاما نداریم)
        pattern_values_str = ",".join(str(v) for v in pattern_values)
        
        # برای دیباگ - چاپ مقادیر قبل از ارسال
        print("pattern_values:", pattern_values)
        print("pattern_values_str:", pattern_values_str)
        
        # --- ارسال پیامک از طریق سرویس آموت ---
        AMOOT_SMS_API_TOKEN = settings.AMOOT_SMS_API_TOKEN
        AMOOT_SMS_API_URL = settings.AMOOT_SMS_API_URL
        
        payload = {
            'token': AMOOT_SMS_API_TOKEN,
            'Mobile': doctor_profile.mobile_number,
            'PatternCodeID': 5340,   # شناسه الگوی شما
            'PatternValues': pattern_values_str,
        }
        
        response = requests.post(AMOOT_SMS_API_URL, data=payload, timeout=10)
        
        if response.status_code == 200:
            logging.info(f"Daily report sent to {doctor_profile.user.get_full_name()} for {target_date}")
            return True, "پیامک با موفقیت ارسال شد"
        else:
            logging.warning(f"SMS failed: {response.text}")
            return False, f"خطا در ارسال: {response.text}"
            
    except Exception as e:
        logging.error(f"Error: {e}")
        return False, str(e)
    
def send_daily_report_page(request):
    """
    صفحه ساده و ناشناس برای ارسال صورت‌حساب روزانه به پزشکان.
    آدرس: /63136149/send/
    """
    result = None
    default_date = (jdatetime.date.today() - timedelta(days=1)).strftime('%Y/%m/%d')
    
    if request.method == 'POST':
        jalali_date_str = request.POST.get('jalali_date', '').strip()
        if not jalali_date_str:
            jalali_date_str = default_date
        
        # تبدیل تاریخ شمسی به میلادی
        try:
            parts = jalali_date_str.replace('-', '/').split('/')
            year, month, day = map(int, parts)
            jalali_date = jdatetime.date(year, month, day)
            target_date = jalali_date.togregorian()
        except Exception as e:
            result = f"<p style='color:red'>خطا در فرمت تاریخ: {e}</p>"
            return render_html_response(result, default_date, request)
        
        # دریافت همه پزشکان فعال
        doctors = DoctorProfile.objects.filter(user__is_active=True)
        output_lines = []
        for doctor in doctors:
            success, msg = send_daily_report_to_doctor(doctor, target_date)
            output_lines.append(f"{doctor.user.get_full_name()}: {'✅ ' + msg if success else '❌ ' + msg}")
        result = "<br>".join(output_lines)
    
    return render_html_response(result, default_date, request)


def render_html_response(result, default_date, request):
    """توابع کمکی برای تولید HTML بدون استفاده از فایل قالب"""
    csrf_token = ''
    if hasattr(request, 'csrf_token'):
        csrf_token = request.csrf_token
    elif 'csrftoken' in request.COOKIES:
        csrf_token = request.COOKIES['csrftoken']
    
    html = f"""
    <!DOCTYPE html>
    <html dir="rtl" lang="fa">
    <head>
        <meta charset="UTF-8">
        <title>ارسال صورت‌حساب روزانه پزشکان</title>
        <style>
            body {{ font-family: Tahoma, sans-serif; background: #f4f4f4; padding: 20px; }}
            .container {{ max-width: 600px; margin: auto; background: white; padding: 20px; border-radius: 8px; box-shadow: 0 0 10px rgba(0,0,0,0.1); }}
            input, button {{ width: 100%; padding: 10px; margin: 10px 0; border: 1px solid #ccc; border-radius: 4px; font-size: 16px; }}
            button {{ background: #4CAF50; color: white; cursor: pointer; }}
            button:hover {{ background: #45a049; }}
            .result {{ background: #f9f9f9; padding: 15px; margin-top: 20px; border-radius: 4px; direction: ltr; text-align: left; font-family: monospace; white-space: pre-wrap; }}
            h2 {{ color: #333; }}
            label {{ font-weight: bold; }}
        </style>
    </head>
    <body>
        <div class="container">
            <h2>ارسال صورت‌حساب روزانه به پزشکان</h2>
            <form method="post">
                <input type="hidden" name="csrfmiddlewaretoken" value="{csrf_token}">
                
                <input type="text" name="jalali_date" value="{default_date}" placeholder="۱۴۰۵/۰۳/۲۰" required>
                <button type="submit">ارسال صورت‌حساب</button>
            </form>
            {"<div class='result'><strong>نتیجه:</strong><br>" + result + "</div>" if result else ""}
        </div>
    </body>
    </html>
    """
    return HttpResponse(html)