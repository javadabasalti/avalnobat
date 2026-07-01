# booking/validators.py
import re
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

def validate_iran_mobile(value):
    """
    اعتبارسنجی شماره همراه ایران
    """
    # حذف فاصله و خط تیره
    mobile_cleaned = re.sub(r'[\s\-]', '', value)
    
    # بررسی اینکه فقط عدد باشد
    if not mobile_cleaned.isdigit():
        raise ValidationError(
            _('شماره همراه باید فقط شامل اعداد باشد'),
            code='invalid_mobile'
        )
    
    # بررسی طول (11 رقم)
    if len(mobile_cleaned) != 11:
        raise ValidationError(
            _('شماره همراه باید 11 رقم باشد'),
            code='invalid_length'
        )
    
    # بررسی شروع با 09
    if not mobile_cleaned.startswith('09'):
        raise ValidationError(
            _('شماره همراه باید با 09 شروع شود'),
            code='invalid_prefix'
        )
    
    # بررسی پیشوندهای معتبر اپراتورها
    valid_prefixes = [
        '0910', '0911', '0912', '0913', '0914', '0915', '0916', '0917', '0918', '0919',
        '0901', '0902', '0903', '0904', '0905',
        '0930', '0933', '0935', '0936', '0937', '0938', '0939',
        '0920', '0921', '0922', '0923', '0924', '0925',
        '0941'  # بعضی اپراتورهای جدید
    ]
    
    if mobile_cleaned[:4] not in valid_prefixes:
        raise ValidationError(
            _('شماره همراه نامعتبر است (پیشوند اپراتور نامعتبر)'),
            code='invalid_operator'
        )
    
    # برگرداندن شماره پاک شده (بدون فاصله و خط تیره)
    return mobile_cleaned


def validate_iran_mobile_optional(value):
    """
    اعتبارسنجی شماره همراه ایران (اختیاری - می‌تواند خالی باشد)
    """
    if value:
        return validate_iran_mobile(value)
    return value