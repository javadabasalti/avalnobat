from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.core.management import call_command
from django.contrib import messages
from io import StringIO
from .models import CustomUser, Specialty, DoctorProfile, DoctorAvailability, Appointment, Review, Holiday

class CustomUserAdmin(UserAdmin):
    model = CustomUser
    list_display = ('username', 'email', 'first_name', 'last_name', 'user_type', 'is_staff')
    fieldsets = UserAdmin.fieldsets + (
        (None, {'fields': ('user_type',)}),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        (None, {'fields': ('user_type',)}),
    )

@admin.register(Specialty)
class SpecialtyAdmin(admin.ModelAdmin):
    list_display = ('name',)
    search_fields = ('name',)

@admin.register(DoctorProfile)
class DoctorProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'specialty', 'phone_number')
    search_fields = ('user__username', 'user__first_name', 'user__last_name', 'specialty__name')
    list_filter = ('specialty',)
    actions = ['run_send_daily_reports']  # <-- اضافه کردن این خط

    def run_send_daily_reports(self, request, queryset):
        """
        اجرای management command 'send_daily_reports' برای ارسال گزارش دیروز به همه پزشکان
        """
        out = StringIO()
        try:
            call_command('send_daily_reports', stdout=out)
            output = out.getvalue()
            self.message_user(request, f"✅ گزارش‌ها با موفقیت ارسال شدند:\n{output}", messages.SUCCESS)
        except Exception as e:
            self.message_user(request, f"❌ خطا در اجرا:\n{str(e)}", messages.ERROR)

    run_send_daily_reports.short_description = "📨 ارسال گزارش روزانه به همه پزشکان (دیروز)"
#adminها (بدون تغییر)
@admin.register(DoctorAvailability)
class DoctorAvailabilityAdmin(admin.ModelAdmin):
    list_display = ('doctor', 'get_day_of_week_display', 'shift', 'start_time', 'end_time', 'is_active')
    list_filter = ('doctor', 'day_of_week', 'shift', 'is_active')
    search_fields = ('doctor__user__username',)

    def get_day_of_week_display(self, obj):
        return obj.get_day_of_week_display()
    get_day_of_week_display.short_description = 'روز هفته'

@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = ('patient_name', 'doctor', 'appointment_datetime', 'status')
    list_filter = ('status', 'doctor', 'appointment_datetime')
    search_fields = ('patient_name', 'doctor__user__username', 'patient__username')
    date_hierarchy = 'appointment_datetime'

@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ('appointment', 'rating')
    list_filter = ('rating',)
    search_fields = ('appointment__patient_name',)

@admin.register(Holiday)
class FixedHolidayAdmin(admin.ModelAdmin):
    list_display = ['code', 'occasion', 'is_active']
    list_filter = ['is_active', 'month']
    search_fields = ['occasion', 'description']
    ordering = ['month', 'day']
    list_editable = ['is_active']
    
    fieldsets = (
        ('اطلاعات تعطیلی', {
            'fields': ('month', 'day', 'occasion', 'description')
        }),
        ('تنظیمات', {
            'fields': ('is_active', 'order')
        }),
    )

admin.site.register(CustomUser, CustomUserAdmin)