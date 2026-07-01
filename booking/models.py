import datetime
from django.db import models
from django.contrib.auth.models import AbstractUser, UserManager
from django.conf import settings
import re
from django.core.exceptions import ValidationError

def validate_iran_mobile(value):
    """
    اعتبارسنجی شماره همراه ایران
    """
    if not value:
        return value
    
    # حذف فاصله و خط تیره
    mobile_cleaned = re.sub(r'[\s\-]', '', str(value))
    
    # بررسی اینکه فقط عدد باشد
    if not mobile_cleaned.isdigit():
        raise ValidationError('شماره همراه باید فقط شامل اعداد باشد')
    
    # بررسی طول (11 رقم)
    if len(mobile_cleaned) != 11:
        raise ValidationError('شماره همراه باید 11 رقم باشد')
    
    # بررسی شروع با 09
    if not mobile_cleaned.startswith('09'):
        raise ValidationError('شماره همراه باید با 09 شروع شود')
    
    # بررسی پیشوندهای معتبر اپراتورها
    valid_prefixes = [
        '0910', '0911', '0912', '0913', '0914', '0915', '0916', '0917', '0918', '0919',
        '0901', '0902', '0903', '0904', '0905',
        '0930', '0933', '0935', '0936', '0937', '0938', '0939',
        '0920', '0921', '0922', '0923', '0924', '0925',
        '0941'
    ]
    
    if mobile_cleaned[:4] not in valid_prefixes:
        raise ValidationError('شماره همراه نامعتبر است')
    
    return mobile_cleaned

def validate_iran_mobile_optional(value):
    """
    اعتبارسنجی شماره همراه ایران (اختیاری)
    """
    if value:
        return validate_iran_mobile(value)
    return value

class CustomUserManager(UserManager):
    def _create_user(self, username, password, **extra_fields):
        """
        Create and save a user with the given username and password.
        """
        if not username:
            raise ValueError("The given username must be set")
        username = self.model.normalize_username(username)
        user = self.model(username=username, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(username, password, **extra_fields)

    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")

        return self._create_user(username, password, **extra_fields)


class CustomUser(AbstractUser):
    email = models.EmailField(blank=True, null=True)
    REQUIRED_FIELDS = []

    USER_TYPE_CHOICES = (
        ("PATIENT", "Patient"),
        ("DOCTOR", "Doctor"),
        ("SECRETARY", "Secretary"),
        ("ADMIN", "Admin"),
    )
    user_type = models.CharField(
        max_length=10, choices=USER_TYPE_CHOICES, default="PATIENT"
    )
    doctor = models.ForeignKey(
        "DoctorProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="secretaries",
    )

    objects = CustomUserManager()

class Specialty(models.Model):
    name = models.CharField(max_length=100, unique=True, verbose_name="نام تخصص")

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "تخصص"
        verbose_name_plural = "تخصص‌ها"

class DoctorProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='doctor_profile')
    specialty = models.ForeignKey(Specialty, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="تخصص")
    address = models.TextField(verbose_name="آدرس مطب", null=True, blank=True)
    phone_number = models.CharField(max_length=20, verbose_name="شماره تلفن مطب", null=True, blank=True)
    mobile_number = models.CharField(max_length=20, verbose_name="شماره همراه", null=True, blank=True)
    photo = models.ImageField(upload_to='doctor_photos/', null=True, blank=True, verbose_name="عکس پزشک")
    biography = models.TextField(blank=True, verbose_name="بیوگرافی")
    visit_fee = models.DecimalField(max_digits=10, decimal_places=0, default=100000, verbose_name="هزینه ویزیت آنلاین")
    booking_days = models.PositiveIntegerField(default=30, verbose_name="تعداد روزهای نمایش نوبت")
    secretary_card_number = models.CharField(max_length=16, blank=True, null=True, verbose_name="شماره کارت منشی")
    secretary_name = models.CharField(max_length=100, blank=True, null=True, verbose_name="نام منشی")
    secretary_mobile = models.CharField(max_length=20, blank=True, null=True, verbose_name="همراه منشی")
    financial_settings_completed = models.BooleanField(default=False, verbose_name="تنظیمات مالی تکمیل شده")

    @property
    def has_availability(self):
        return self.availabilities.exists()

    def __str__(self):
        return f"دکتر {self.user.get_full_name()}"

    class Meta:
        verbose_name = "پروفایل پزشک"
        verbose_name_plural = "پروفایل پزشکان"

class DoctorAvailability(models.Model):
    SHIFT_CHOICES = (
        ('MORNING', 'صبح'),
        ('AFTERNOON', 'بعدازظهر'),
    )
    DAY_CHOICES = (
        (5, 'شنبه'),
        (6, 'یکشنبه'),
        (0, 'دوشنبه'),
        (1, 'سه‌شنبه'),
        (2, 'چهارشنبه'),
        (3, 'پنجشنبه'),
        (4, 'جمعه'),
    )

    doctor = models.ForeignKey(DoctorProfile, on_delete=models.CASCADE, related_name='availabilities', verbose_name="پزشک")
    day_of_week = models.IntegerField(choices=DAY_CHOICES, verbose_name="روز هفته")
    shift = models.CharField(max_length=10, choices=SHIFT_CHOICES, verbose_name="شیفت کاری")
    start_time = models.TimeField(verbose_name="ساعت شروع")
    end_time = models.TimeField(verbose_name="ساعت پایان")
    visit_count = models.PositiveIntegerField(default=20, verbose_name="تعداد ویزیت")
    is_active = models.BooleanField(default=True, verbose_name="فعال/غیرفعال")

    def __str__(self):
        return f"{self.doctor} - {self.get_day_of_week_display()} {self.get_shift_display()}"

    class Meta:
        verbose_name = "زمان‌بندی پزشک"
        verbose_name_plural = "زمان‌بندی پزشکان"
        unique_together = ('doctor', 'day_of_week', 'shift')

class Appointment(models.Model):
    STATUS_CHOICES = (
        (1, 'رزرو شده'),
        (2, 'تکمیل شده'),
        (3, 'لغو شده'),
        (4, 'در انتظار پرداخت'),
    )
    INSURANCE_CHOICES = (
         ("TAMIN", "تامین اجتماعی"),
         ("KHADAMAT", "خدمات درمانی"),
         ("ARTESH", "نیروی مسلح"),
         ("AZAD", "آزاد"),
    )

    doctor = models.ForeignKey(DoctorProfile, on_delete=models.CASCADE, related_name='appointments', verbose_name="پزشک")
    patient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='appointments', verbose_name="بیمار", null=True, blank=True)
    appointment_datetime = models.DateTimeField(verbose_name="زمان نوبت")
    patient_name = models.CharField(max_length=100, verbose_name="نام بیمار")
    patient_phone = models.CharField(max_length=20, verbose_name="شماره همراه بیمار" ,validators=[validate_iran_mobile])
    patient_national_id = models.CharField(max_length=10, verbose_name="کد ملی بیمار", null=True, blank=True)
    insurance_type = models.CharField(max_length=10, choices=INSURANCE_CHOICES, verbose_name="نوع بیمه", default='AZAD')
    problem_description = models.TextField(blank=True, verbose_name="شرح مشکل")
    status = models.IntegerField(choices=STATUS_CHOICES, default=4)
    created_at = models.DateTimeField(auto_now_add=True)
    payment_order_id = models.BigIntegerField(unique=True, null=True, blank=True, verbose_name="شناسه یکتای پرداخت")
    
    # Fields for secretary panel
    PAYMENT_METHOD_CHOICES = (
        (1, 'کارت خوان'),
        (2, 'نقدی'),
        (3, 'کارت به کارت'),
        (4, 'رایگان'),
    )
    visit_fee_paid = models.DecimalField(max_digits=10, decimal_places=0, null=True, blank=True, verbose_name="مبلغ ویزیت دریافتی")
    service_description = models.CharField(max_length=255, default="حق ویزیت", verbose_name="شرح خدمات")
    payment_method = models.IntegerField(choices=PAYMENT_METHOD_CHOICES, null=True, blank=True, verbose_name="نوع پرداخت")

    def __str__(self):
        return f"نوبت برای {self.patient_name} نزد {self.doctor} در تاریخ {self.appointment_datetime.strftime('%Y-%m-%d %H:%M')}"

    # ============================================================
    # متد save اصلاح شده - اضافه کنید
    # ============================================================
    def save(self, *args, **kwargs):
        """قبل از ذخیره، مقدار visit_fee_paid را تمیز کن"""
        # تمیز کردن visit_fee_paid اگر مقدار داشته باشد
        if self.visit_fee_paid is not None:
            if isinstance(self.visit_fee_paid, str):
                # حذف کاما و فاصله
                cleaned = self.visit_fee_paid.replace(',', '').replace(' ', '')
                
                # تبدیل اعداد فارسی/عربی به انگلیسی
                persian = '۰۱۲۳۴۵۶۷۸۹'
                arabic = '٠١٢٣٤٥٦٧٨٩'
                english = '0123456789'
                for i in range(10):
                    cleaned = cleaned.replace(persian[i], english[i])
                    cleaned = cleaned.replace(arabic[i], english[i])
                
                # حذف همه چیز بجز اعداد
                import re
                cleaned = re.sub(r'[^\d]', '', cleaned)
                
                # تبدیل به عدد
                if cleaned:
                    try:
                        self.visit_fee_paid = int(cleaned)
                    except (ValueError, TypeError):
                        self.visit_fee_paid = None
                else:
                    self.visit_fee_paid = None
        
        super().save(*args, **kwargs)

    class Meta:
        verbose_name = "نوبت"
        verbose_name_plural = "نوبت‌ها"
        ordering = ['-appointment_datetime']

class Review(models.Model):
    RATING_CHOICES = (
        (1, '۱ ستاره'),
        (2, '۲ ستاره'),
        (3, '۳ ستاره'),
        (4, '۴ ستاره'),
        (5, '۵ ستاره'),
    )

    appointment = models.OneToOneField(Appointment, on_delete=models.CASCADE, related_name='review', verbose_name="نوبت مربوطه")
    rating = models.IntegerField(choices=RATING_CHOICES, verbose_name="امتیاز")
    comment = models.TextField(blank=True, verbose_name="نظر")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"نظر برای نوبت شماره {self.appointment.id}"

    class Meta:
        verbose_name = "نظر"
        verbose_name_plural = "نظرات"

# در models.py - کلاس DailyExpense را اصلاح کنید

class DailyExpense(models.Model):
    doctor = models.ForeignKey(DoctorProfile, on_delete=models.CASCADE, related_name='expenses', verbose_name="پزشک")
    date = models.DateField(default=datetime.date.today, verbose_name="تاریخ")
    description = models.CharField(max_length=255, verbose_name="شرح هزینه/پرداخت")
    amount = models.DecimalField(max_digits=10, decimal_places=0)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.description} - {self.amount} در تاریخ {self.date}"

    def _clean_amount_value(self, value):
        """
        تمیز کردن مقدار مبلغ
        """
        if value is None:
            return 0
        
        # تبدیل به رشته
        raw_amount = str(value)
        
        # حذف کاما و فاصله
        raw_amount = raw_amount.replace(',', '').replace(' ', '')
        
        # تبدیل اعداد فارسی به انگلیسی
        persian_digits = '۰۱۲۳۴۵۶۷۸۹'
        english_digits = '0123456789'
        for p, e in zip(persian_digits, english_digits):
            raw_amount = raw_amount.replace(p, e)
        
        # تبدیل اعداد عربی به انگلیسی
        arabic_digits = '٠١٢٣٤٥٦٧٨٩'
        for a, e in zip(arabic_digits, english_digits):
            raw_amount = raw_amount.replace(a, e)
        
        # حذف همه چیز بجز اعداد و علامت منفی
        import re
        raw_amount = re.sub(r'[^\d-]', '', raw_amount)
        
        # اگر فقط علامت منفی بود یا خالی شد
        if not raw_amount or raw_amount == '-':
            return 0
        
        # تبدیل به عدد صحیح
        try:
            amount_float = float(raw_amount)
            amount_int = int(amount_float)
            return amount_int
        except (ValueError, TypeError):
            return 0

    def save(self, *args, **kwargs):
        """قبل از ذخیره، مقدار amount را تمیز کن"""
        # تمیز کردن مقدار amount
        self.amount = self._clean_amount_value(self.amount)
        
        # اگر مقدار خیلی بزرگ بود، محدود کن
        if abs(self.amount) > 9999999999:  # حداکثر 10 رقم
            self.amount = 0
        
        super().save(*args, **kwargs)

    class Meta:
        verbose_name = "هزینه/پرداخت روزانه"
        verbose_name_plural = "هزینه‌ها و پرداخت‌های روزانه"
        ordering = ['-date', '-created_at']

class TimeSlotException(models.Model):
    doctor = models.ForeignKey(DoctorProfile, on_delete=models.CASCADE, related_name='exceptions')
    datetime_slot = models.DateTimeField(verbose_name="بازه زمانی")
    is_cancellation = models.BooleanField(default=True)

    def __str__(self):
        return f"اسلات لغو شده برای {self.doctor} در {self.datetime_slot}"

    class Meta:
        verbose_name = "استثناء زمانی"
        verbose_name_plural = "استثناهای زمانی"
        unique_together = ('doctor', 'datetime_slot')

class InsuranceFee(models.Model):
    doctor = models.ForeignKey(DoctorProfile, on_delete=models.CASCADE, related_name='insurance_fees', verbose_name="پزشک")
    insurance_type = models.CharField(max_length=10, choices=Appointment.INSURANCE_CHOICES, verbose_name="نوع بیمه")
    fee = models.DecimalField(max_digits=10, decimal_places=0, verbose_name="مبلغ ویزیت")

    def __str__(self):
        return f"هزینه بیمه {self.get_insurance_type_display()} برای {self.doctor}"

    class Meta:
        verbose_name = "هزینه بیمه"
        verbose_name_plural = "هزینه‌های بیمه"
        unique_together = ('doctor', 'insurance_type')

class Holiday(models.Model):
  
    # ماه شمسی (1 تا 12)
    month = models.PositiveSmallIntegerField(verbose_name="ماه")
    
    # روز شمسی (1 تا 31)
    day = models.PositiveSmallIntegerField(verbose_name="روز")
    
    # نام مناسبت
    occasion = models.CharField(max_length=200, verbose_name="مناسبت")
    
    # توضیحات (اختیاری)
    description = models.TextField(blank=True, null=True, verbose_name="توضیحات")
    
    # فعال/غیرفعال (در صورت نیاز به غیرفعال کردن موقت)
    is_active = models.BooleanField(default=True, verbose_name="فعال")
    
    # ترتیب نمایش
    order = models.PositiveSmallIntegerField(default=0, verbose_name="ترتیب")
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['month', 'day']
        verbose_name = "تعطیلی ثابت"
        verbose_name_plural = "تعطیلات ثابت"
        unique_together = ['month', 'day']  # جلوگیری از ثبت تکراری
        indexes = [
            models.Index(fields=['month', 'day']),
        ]
    
    def __str__(self):
        return f"{self.month:02d}/{self.day:02d} - {self.occasion}"
    
    @property
    def code(self):
        """کد ماه و روز مثل '0113'"""
        return f"{self.month:02d}{self.day:02d}"
    
    @classmethod
    def is_holiday(cls, month, day):
        try:
            holiday = cls.objects.get(month=month, day=day, is_active=True)
            return True, holiday.occasion
        except cls.DoesNotExist:
            return False, None
    
    @classmethod
    def is_holiday_by_jalali(cls, jalali_date):
        return cls.is_holiday(jalali_date.month, jalali_date.day)
    
    @classmethod
    def get_all_holidays(cls):
        """دریافت همه تعطیلات به صورت دیکشنری"""
        return {
            f"{h.month:02d}{h.day:02d}": h.occasion 
            for h in cls.objects.filter(is_active=True)
        }