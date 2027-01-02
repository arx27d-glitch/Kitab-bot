"""Naye features ke texts, sab 21 languages mein."""
from .i18n import T

KEYS = ("wl_new", "req_soon", "exp_soon")
TEXTS = {
    'en': ('New file for your watchlist: {name}', 'Your request “{name}” is coming soon.', 'Your Premium ends on {date}.'),
    'fa': ('فایل جدید برای فهرست تماشای شما: {name}', 'درخواست شما «{name}» به\u200cزودی اضافه می\u200cشود.', 'اشتراک ویژهٔ شما در {date} تمام می\u200cشود.'),
    'uz': ('Tomosha ro‘yxatingiz uchun yangi fayl: {name}', '“{name}” so‘rovingiz tez orada qo‘shiladi.', 'Premium muddatingiz {date} kuni tugaydi.'),
    'ru': ('Новый файл для вашего списка: {name}', 'Ваш запрос «{name}» скоро будет добавлен.', 'Ваш Premium заканчивается {date}.'),
    'es': ('Nuevo archivo para tu lista: {name}', 'Tu pedido «{name}» llegará pronto.', 'Tu Premium termina el {date}.'),
    'ar': ('ملف جديد لقائمة المشاهدة: {name}', 'طلبك «{name}» سيضاف قريبًا.', 'ينتهي اشتراكك المميز في {date}.'),
    'tr': ('İzleme listeniz için yeni dosya: {name}', '“{name}” isteğiniz yakında eklenecek.', 'Premium üyeliğiniz {date} tarihinde bitiyor.'),
    'hi': ('आपकी वॉचलिस्ट के लिए नई फ़ाइल: {name}', 'आपकी रिक्वेस्ट “{name}” जल्द आ रही है।', 'आपका प्रीमियम {date} को खत्म होगा।'),
    'vi': ('Tệp mới cho danh sách xem của bạn: {name}', 'Yêu cầu “{name}” của bạn sẽ sớm có.', 'Premium của bạn hết hạn vào {date}.'),
    'uk': ('Новий файл для вашого списку: {name}', 'Ваш запит «{name}» скоро буде додано.', 'Ваш Premium закінчується {date}.'),
    'id': ('File baru untuk daftar tontonan Anda: {name}', 'Permintaan Anda “{name}” segera hadir.', 'Premium Anda berakhir pada {date}.'),
    'ms': ('Fail baharu untuk senarai tontonan anda: {name}', 'Permintaan anda “{name}” akan tiba tidak lama lagi.', 'Premium anda tamat pada {date}.'),
    'ko': ('관심 목록의 새 파일: {name}', '요청하신 “{name}”이(가) 곧 추가됩니다.', '프리미엄이 {date}에 만료됩니다.'),
    'pt': ('Novo arquivo para sua lista: {name}', 'Seu pedido “{name}” chega em breve.', 'Seu Premium termina em {date}.'),
    'zh': ('您的片单有新文件：{name}', '您请求的“{name}”即将上线。', '您的高级会员将于 {date} 到期。'),
    'fr': ('Nouveau fichier pour votre liste : {name}', 'Votre demande « {name} » arrive bientôt.', 'Votre Premium se termine le {date}.'),
    'de': ('Neue Datei für deine Merkliste: {name}', 'Dein Wunsch „{name}“ kommt bald.', 'Dein Premium endet am {date}.'),
    'it': ('Nuovo file per la tua lista: {name}', 'La tua richiesta «{name}» arriverà presto.', 'Il tuo Premium scade il {date}.'),
    'he': ('קובץ חדש לרשימת הצפייה שלך: {name}', 'הבקשה שלך “{name}” תתווסף בקרוב.', 'הפרימיום שלך מסתיים ב־{date}.'),
    'nl': ('Nieuw bestand voor je kijklijst: {name}', 'Je verzoek “{name}” komt binnenkort.', 'Je Premium eindigt op {date}.'),
    'sv': ('Ny fil för din bevakningslista: {name}', 'Din önskan ”{name}” kommer snart.', 'Din Premium upphör {date}.'),
}

for _lang, _texts in TEXTS.items():
    T.setdefault(_lang, {}).update(zip(KEYS, _texts))
