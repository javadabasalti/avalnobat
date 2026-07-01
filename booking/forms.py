from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth import get_user_model
from django import forms
from .models import DoctorAvailability, Appointment, Specialty, DoctorProfile, Review
import re

User = get_user_model()

class DoctorRegistrationForm(UserCreationForm):
    first_name = forms.CharField(max_length=30, required=True, label="نام", widget=forms.TextInput(attrs={'placeholder': 'نام'}))
    last_name = forms.CharField(max_length=30, required=True, label="نام خانوادگی", widget=forms.TextInput(attrs={'placeholder': 'نام خانوادگی'}))
    email = forms.EmailField(required=False, label="ایمیل", widget=forms.EmailInput(attrs={'placeholder': 'ایمیل (اختیاری)'}))

    specialty = forms.ModelChoiceField(queryset=Specialty.objects.all(), required=True, label="تخصص")
    address = forms.CharField(max_length=255, required=True, label="آدرس مطب", widget=forms.TextInput(attrs={'placeholder': 'آدرس مطب'}))
    phone_number = forms.CharField(max_length=20, required=True, label="شماره تلفن مطب", widget=forms.TextInput(attrs={'placeholder': 'شماره تلفن مطب'}))
    mobile_number = forms.CharField(max_length=20, required=True, label="شماره همراه", widget=forms.TextInput(attrs={'placeholder': 'شماره همراه'}))
    medical_id = forms.CharField(max_length=20, required=True, label="شماره نظام پزشکی", widget=forms.TextInput(attrs={'placeholder': 'شماره نظام پزشکی'}))
    photo = forms.ImageField(required=False, label="عکس پروفایل")
    biography = forms.CharField(widget=forms.Textarea(attrs={'placeholder': 'بیوگرافی'}), required=False, label="بیوگرافی")

    def __init__(self, *args, **kwargs):
        super(DoctorRegistrationForm, self).__init__(*args, **kwargs)
        self.fields['username'].widget.attrs['placeholder'] = 'نام کاربری'
        self.fields['password2'].widget.attrs['placeholder'] = 'تکرار رمز عبور'
        self.fields['password2'].label = "تکرار رمز عبور"
        self.fields['password1'].widget.attrs['placeholder'] = 'رمز عبور'


    class Meta(UserCreationForm.Meta):
        model = User
        fields = UserCreationForm.Meta.fields + ('first_name', 'last_name', 'email',)

    def save(self, commit=True):
        user = super().save(commit=False)
        user.user_type = 'DOCTOR'
        if commit:
            user.save()
            DoctorProfile.objects.create(
                user=user,
                specialty=self.cleaned_data.get('specialty'),
                address=self.cleaned_data.get('address'),
                phone_number=self.cleaned_data.get('phone_number'),
                mobile_number=self.cleaned_data.get('mobile_number'),
                photo=self.cleaned_data.get('photo'),
                biography=self.cleaned_data.get('biography')
            )
        return user

class DoctorAvailabilityForm(forms.ModelForm):
    class Meta:
        model = DoctorAvailability
        fields = ['day_of_week', 'shift', 'start_time', 'end_time', 'visit_count', 'is_active']
        widgets = {
            'start_time': forms.TimeInput(format='%H:%M', attrs={'placeholder': 'HH:MM'}),
            'end_time': forms.TimeInput(format='%H:%M', attrs={'placeholder': 'HH:MM'}),
        }
        labels = {
            'day_of_week': 'روز هفته',
            'shift': 'شیفت کاری',
            'start_time': 'ساعت شروع',
            'end_time': 'ساعت پایان',
            'visit_count': 'تعداد ویزیت',
            'is_active': 'فعال باشد',
        }

from .models import DailyExpense

class AppointmentBookingForm(forms.ModelForm):
    class Meta:
        model = Appointment
        fields = ['patient_name', 'patient_phone', 'patient_national_id', 'insurance_type', 'problem_description']
        labels = {
            'patient_name': 'نام و نام خانوادگی',
            'patient_phone': 'شماره همراه',
            'patient_national_id': 'کد ملی',
            'insurance_type': 'نوع بیمه',
            'problem_description': 'شرح مختصر مشکل (اختیاری)',  
        }
        widgets = {
            'problem_description': forms.Textarea(attrs={'rows': 3}),
        }

class ReviewForm(forms.ModelForm):
    class Meta:
        model = Review
        fields = ['rating', 'comment']
        labels = {
            'rating': 'امتیاز',
            'comment': 'نظر',
        }
        widgets = {
            'comment': forms.Textarea(attrs={'rows': 3}),
        }

class AppointmentUpdateForm(forms.ModelForm):
    class Meta:
        model = Appointment
        fields = ['visit_fee_paid', 'service_description', 'payment_method', 'insurance_type', 'problem_description']
        labels = {
            'visit_fee_paid': 'مبلغ دریافتی',
            'service_description': 'شرح خدمات',
            'payment_method': 'نحوه پرداخت',
            'insurance_type': 'نوع بیمه',
            'problem_description': 'شرح حال بیمار',
        }
        widgets = {
            'visit_fee_paid': forms.TextInput(attrs={
                'class': 'number-input',
                'style': 'width: 130px; text-align: center; font-family: monospace; direction: ltr;'
            }),
        }
    
    def clean_visit_fee_paid(self):
        """تمیز کردن مبلغ دریافتی - حذف کاما و تبدیل به عدد"""
        value = self.cleaned_data.get('visit_fee_paid')
        
        if value is None or value == '':
            return None
        
        raw_value = str(value)
        
        # حذف کاما و فاصله
        raw_value = raw_value.replace(',', '').replace(' ', '')
        
        # تبدیل اعداد فارسی/عربی به انگلیسی
        persian_digits = '۰۱۲۳۴۵۶۷۸۹'
        arabic_digits = '٠١٢٣٤٥٦٧٨٩'
        english_digits = '0123456789'
        
        for p, e in zip(persian_digits, english_digits):
            raw_value = raw_value.replace(p, e)
        for a, e in zip(arabic_digits, english_digits):
            raw_value = raw_value.replace(a, e)
        
        # حذف همه چیز بجز اعداد
        import re
        raw_value = re.sub(r'[^\d]', '', raw_value)
        
        if not raw_value:
            return None
        
        try:
            return int(raw_value)
        except (ValueError, TypeError):
            return None
    
    def clean(self):
        return self.cleaned_data
         
from .models import DailyExpense, DoctorProfile

class DailyExpenseForm(forms.ModelForm):
    class Meta:
        model = DailyExpense
        fields = ['description', 'amount']
        labels = {
            'description': 'شرح هزینه/پرداخت',
            'amount': 'مبلغ (به تومان)',
        }
        widgets = {
            'description': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'مثلاً: هزینه آب و برق'
            }),
            'amount': forms.TextInput(attrs={
                'class': 'form-control number-input',
                'placeholder': 'مثال: 250,000 یا 250000',
                'maxlength': '15',
                'style': 'direction: ltr; text-align: right; font-family: monospace;'
            }),
        }
    
    def clean_amount(self):
        """
        تمیز کردن و اعتبارسنجی مبلغ
        - حذف کاما
        - تبدیل اعداد فارسی/عربی به انگلیسی
        - حذف حروف و کاراکترهای غیرمجاز
        - تبدیل به عدد صحیح
        """
        amount = self.cleaned_data.get('amount')
        
        # اگر مقدار خالی بود
        if amount is None or amount == '':
            raise forms.ValidationError('لطفاً مبلغ را وارد کنید.')
        
        # تبدیل به رشته
        raw_amount = str(amount)
        
        # 1. حذف کاما و فاصله
        raw_amount = raw_amount.replace(',', '').replace(' ', '')
        
        # 2. تبدیل اعداد فارسی به انگلیسی
        persian_digits = '۰۱۲۳۴۵۶۷۸۹'
        english_digits = '0123456789'
        for p, e in zip(persian_digits, english_digits):
            raw_amount = raw_amount.replace(p, e)
        
        # 3. تبدیل اعداد عربی به انگلیسی
        arabic_digits = '٠١٢٣٤٥٦٧٨٩'
        for a, e in zip(arabic_digits, english_digits):
            raw_amount = raw_amount.replace(a, e)
        
        # 4. حذف همه چیز بجز اعداد و علامت منفی
        raw_amount = re.sub(r'[^\d-]', '', raw_amount)
        
        # 5. اگر فقط علامت منفی بود یا خالی شد
        if not raw_amount or raw_amount == '-':
            raise forms.ValidationError('لطفاً یک عدد معتبر وارد کنید (مثال: 250000 یا 250,000)')
        
        # 6. تبدیل به عدد صحیح
        try:
            amount_int = int(float(raw_amount))
            if abs(amount_int) > 9999999999:
                raise forms.ValidationError('مبلغ وارد شده خیلی بزرگ است (حداکثر 10 رقم).')
            return amount_int
        except (ValueError, TypeError):
            raise forms.ValidationError('مبلغ وارد شده معتبر نیست. لطفاً یک عدد وارد کنید.')
    
    def clean_description(self):
        """اعتبارسنجی توضیحات"""
        description = self.cleaned_data.get('description', '')
        description = description.strip()
        
        if not description:
            raise forms.ValidationError('لطفاً شرح را وارد کنید.')
        
        if len(description) > 255:
            raise forms.ValidationError('توضیحات نمی‌تواند بیشتر از ۲۵۵ کاراکتر باشد.')
        
        return description
    
class UserUpdateForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'email']
        labels = {
            'first_name': 'نام',
            'last_name': 'نام خانوادگی',
            'email': 'ایمیل (اختیاری)',
        }

class DoctorProfileUpdateForm(forms.ModelForm):
    class Meta:
        model = DoctorProfile
        fields = ['specialty', 'address', 'phone_number', 'photo', 'biography', 'visit_fee', 'booking_days', 'secretary_card_number', 'secretary_name', 'secretary_mobile']
        labels = {
            'specialty': 'تخصص',
            'address': 'آدرس مطب',
            'phone_number': 'شماره تلفن مطب',
            'photo': 'عکس پروفایل',
            'biography': 'بیوگرافی',
            'visit_fee': 'هزینه ویزیت (تومان)',
            'booking_days': 'تعداد روزهای نمایش نوبت',
            'secretary_card_number': 'شماره کارت منشی',
            'secretary_name': 'نام منشی',
            'secretary_mobile': 'همراه منشی',
        }

class SecretarySignUpForm(forms.ModelForm):
    doctor_username = forms.CharField(max_length=150, required=True, label="نام کاربری پزشک")

    class Meta:
        model = User
        fields = ('first_name', 'last_name', 'username', 'password')
        widgets = {
            'password': forms.PasswordInput(),
        }

    def clean_doctor_username(self):
        doctor_username = self.cleaned_data.get('doctor_username')
        try:
            doctor_user = User.objects.get(username=doctor_username, user_type='DOCTOR')
            self.doctor_profile = doctor_user.doctor_profile
        except User.DoesNotExist:
            raise forms.ValidationError("پزشکی با این نام کاربری یافت نشد.")
        return doctor_username

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password"])
        user.user_type = 'SECRETARY'
        user.doctor = self.doctor_profile
        if commit:
            user.save()
        return user


class PasswordResetRequestForm(forms.Form):
    mobile_number = forms.CharField(label="شماره همراه", max_length=11,
                                    widget=forms.TextInput(attrs={'placeholder': '09...'}))

    def clean_mobile_number(self):
        mobile = self.cleaned_data.get('mobile_number')
        if not (mobile.isdigit() and len(mobile) == 11 and mobile.startswith('09')):
            raise forms.ValidationError("شماره همراه نامعتبر است.")
        if not DoctorProfile.objects.filter(mobile_number=mobile).exists():
            raise forms.ValidationError("پزشکی با این شماره همراه یافت نشد.")
        return mobile


class PasswordResetVerifyForm(forms.Form):
    otp = forms.CharField(label="کد تایید", max_length=6,
                          widget=forms.TextInput(attrs={'placeholder': 'کد ۶ رقمی'}))
    new_password1 = forms.CharField(label="رمز عبور جدید", widget=forms.PasswordInput)
    new_password2 = forms.CharField(label="تکرار رمز عبور جدید", widget=forms.PasswordInput)

    def clean(self):
        cleaned_data = super().clean()
        new_password1 = cleaned_data.get("new_password1")
        new_password2 = cleaned_data.get("new_password2")

        if new_password1 and new_password2 and new_password1 != new_password2:
            raise forms.ValidationError("رمزهای عبور با یکدیگر مطابقت ندارند.")
        return cleaned_data