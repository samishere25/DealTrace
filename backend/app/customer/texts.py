# ruff: noqa: RUF001
"""The words the server writes on the customer page, in every language the page offers.

English plus the five languages California's Civil Code 1632 names for translated consumer contracts (Spanish, Chinese,
Tagalog, Vietnamese, Korean), and Hindi and Punjabi for the Fresno and Sacramento rooftops. Every translated legal line
says it is a courtesy translation: the signed contract is what counts. The page's own labels are in the frontend
(features/customer/i18n.ts). Translations should be checked by a native speaker before real customers see them.
"""

from typing import Literal, get_args

Lang = Literal["en", "es", "zh", "vi", "ko", "tl", "hi", "pa"]
LANGS: tuple[Lang, ...] = get_args(Lang)

FORM = "“3-Day Right to Cancel Used Car Purchase or Lease”"

TEXT: dict[Lang, dict[str, str]] = {
    "en": {
        "optional": "Optional – not required",
        "applies": (
            f"California gives you 3 days to cancel this used-vehicle purchase (Civil Code 1784.43). The dealer must "
            f"give you a separate form called {FORM}. Ask for it before you sign, and keep it."
        ),
        "not_applies": (
            "California's 3-day right to cancel (Civil Code 1784.43) covers used vehicles{limit}. {why}, so it does "
            "not apply here. Read every page before you sign; you can take the documents home to read first."
        ),
        "limit": " sold for ${limit} or less",
        "new": "This vehicle is new",
        "not_covered": "This purchase is not covered",
    },
    "es": {
        "optional": "Opcional – no es obligatorio",
        "applies": (
            "California le da 3 días para cancelar esta compra de un vehículo usado (Código Civil 1784.43). El "
            f"concesionario debe darle un formulario aparte llamado {FORM} (derecho a cancelar en 3 días). Pídalo "
            "antes de firmar y guárdelo. Traducción de cortesía: el contrato firmado es el que cuenta."
        ),
        "not_applies": (
            "El derecho de California a cancelar en 3 días (Código Civil 1784.43) cubre vehículos usados{limit}. "
            "{why}, así que no aplica aquí. Lea cada página antes de firmar; puede llevarse los documentos a casa para "
            "leerlos primero. Traducción de cortesía: el contrato firmado es el que cuenta."
        ),
        "limit": " vendidos por ${limit} o menos",
        "new": "Este vehículo es nuevo",
        "not_covered": "Esta compra no está cubierta",
    },
    "zh": {
        "optional": "可选 – 非必需",
        "applies": (
            "加州给予您 3 天时间取消这笔二手车购买（《民法典》第 1784.43 条）。经销商必须另外给您一份名为"
            f"{FORM}（3 天内取消二手车购买或租赁的权利）的表格。请在签字前索取并妥善保管。"
            "译文仅供参考：以签署的合同为准。"
        ),
        "not_applies": (
            "加州的 3 天取消权（《民法典》第 1784.43 条）适用于{limit}二手车。{why}，因此此处不适用。"
            "签字前请阅读每一页；您可以先把文件带回家阅读。译文仅供参考：以签署的合同为准。"
        ),
        "limit": "售价不超过 ${limit} 的",
        "new": "这辆车是新车",
        "not_covered": "这笔购买不在适用范围内",
    },
    "vi": {
        "optional": "Tùy chọn – không bắt buộc",
        "applies": (
            "California cho bạn 3 ngày để hủy giao dịch mua xe đã qua sử dụng này (Bộ luật Dân sự 1784.43). Đại lý "
            f"phải đưa cho bạn một mẫu đơn riêng tên là {FORM} (quyền hủy mua hoặc thuê xe đã qua sử dụng trong 3 "
            "ngày). Hãy xin mẫu này trước khi ký và giữ lại. Bản dịch tham khảo: hợp đồng đã ký mới là căn cứ."
        ),
        "not_applies": (
            "Quyền hủy trong 3 ngày của California (Bộ luật Dân sự 1784.43) áp dụng cho xe đã qua sử dụng{limit}. "
            "{why}, nên quyền này không áp dụng ở đây. Hãy đọc từng trang trước khi ký; bạn có thể mang giấy tờ về "
            "nhà đọc trước. Bản dịch tham khảo: hợp đồng đã ký mới là căn cứ."
        ),
        "limit": " bán với giá ${limit} trở xuống",
        "new": "Xe này là xe mới",
        "not_covered": "Giao dịch này không thuộc phạm vi áp dụng",
    },
    "ko": {
        "optional": "선택 사항 – 필수 아님",
        "applies": (
            "캘리포니아주는 이 중고차 구매를 3일 이내에 취소할 수 있는 권리를 드립니다(민법 1784.43조). 딜러는 "
            f"{FORM}(중고차 구매 또는 리스 3일 내 취소 권리)라는 별도의 양식을 드려야 합니다. 서명하기 전에 "
            "요청하고 보관하세요. 참고용 번역: 서명한 계약서가 기준입니다."
        ),
        "not_applies": (
            "캘리포니아주의 3일 내 취소 권리(민법 1784.43조)는 {limit}중고차에 적용됩니다. {why} 여기에는 적용되지 "
            "않습니다. 서명하기 전에 모든 페이지를 읽으세요. 서류를 집에 가져가 먼저 읽어 보셔도 됩니다. "
            "참고용 번역: 서명한 계약서가 기준입니다."
        ),
        "limit": "판매 가격이 ${limit} 이하인 ",
        "new": "이 차량은 신차이므로",
        "not_covered": "이 구매는 적용 대상이 아니므로",
    },
    "tl": {
        "optional": "Opsyonal – hindi kailangan",
        "applies": (
            "Binibigyan ka ng California ng 3 araw para kanselahin ang pagbili ng segunda-manong sasakyang ito (Civil "
            f"Code 1784.43). Dapat kang bigyan ng dealer ng hiwalay na form na tinatawag na {FORM} (karapatang "
            "magkansela ng pagbili o lease ng segunda-manong sasakyan sa loob ng 3 araw). Hingin ito bago ka pumirma, "
            "at itago ito. Pagsasaling pantulong lamang: ang nilagdaang kontrata ang masusunod."
        ),
        "not_applies": (
            "Ang karapatang magkansela sa loob ng 3 araw ng California (Civil Code 1784.43) ay para sa mga "
            "segunda-manong sasakyan{limit}. {why}, kaya hindi ito saklaw dito. Basahin ang bawat pahina bago "
            "pumirma; maaari mong iuwi muna ang mga dokumento para basahin. Pagsasaling pantulong lamang: ang "
            "nilagdaang kontrata ang masusunod."
        ),
        "limit": " na nabili sa halagang ${limit} o mas mababa",
        "new": "Bago ang sasakyang ito",
        "not_covered": "Hindi saklaw ang pagbiling ito",
    },
    "hi": {
        "optional": "वैकल्पिक – ज़रूरी नहीं",
        "applies": (
            "कैलिफ़ोर्निया आपको इस पुरानी गाड़ी की खरीद को रद्द करने के लिए 3 दिन देता है (सिविल कोड 1784.43)। डीलर को "
            f"आपको {FORM} (पुरानी गाड़ी की खरीद या लीज़ 3 दिन में रद्द करने का अधिकार) नाम का एक अलग फ़ॉर्म देना "
            "होगा। साइन करने से पहले इसे माँगें और संभालकर रखें। सुविधा के लिए अनुवाद: साइन किया हुआ कॉन्ट्रैक्ट ही "
            "मान्य है।"
        ),
        "not_applies": (
            "कैलिफ़ोर्निया का 3 दिन में रद्द करने का अधिकार (सिविल कोड 1784.43) {limit}पुरानी गाड़ियों पर लागू होता है। "
            "{why}, इसलिए यह यहाँ लागू नहीं होता। साइन करने से पहले हर पेज पढ़ें; आप दस्तावेज़ पहले पढ़ने के लिए घर "
            "ले जा सकते हैं। सुविधा के लिए अनुवाद: साइन किया हुआ कॉन्ट्रैक्ट ही मान्य है।"
        ),
        "limit": "${limit} या उससे कम में बिकी ",
        "new": "यह गाड़ी नई है",
        "not_covered": "यह खरीद इसके दायरे में नहीं आती",
    },
    "pa": {
        "optional": "ਵਿਕਲਪਿਕ – ਲਾਜ਼ਮੀ ਨਹੀਂ",
        "applies": (
            "ਕੈਲੀਫ਼ੋਰਨੀਆ ਤੁਹਾਨੂੰ ਇਸ ਪੁਰਾਣੀ ਗੱਡੀ ਦੀ ਖਰੀਦ ਰੱਦ ਕਰਨ ਲਈ 3 ਦਿਨ ਦਿੰਦਾ ਹੈ (ਸਿਵਲ ਕੋਡ 1784.43)। ਡੀਲਰ ਨੂੰ ਤੁਹਾਨੂੰ "
            f"{FORM} (ਪੁਰਾਣੀ ਗੱਡੀ ਦੀ ਖਰੀਦ ਜਾਂ ਲੀਜ਼ 3 ਦਿਨਾਂ ਵਿੱਚ ਰੱਦ ਕਰਨ ਦਾ ਹੱਕ) ਨਾਂ ਦਾ ਇੱਕ ਵੱਖਰਾ ਫ਼ਾਰਮ ਦੇਣਾ ਪਵੇਗਾ। "
            "ਦਸਤਖ਼ਤ ਕਰਨ ਤੋਂ ਪਹਿਲਾਂ ਇਹ ਮੰਗੋ ਅਤੇ ਸੰਭਾਲ ਕੇ ਰੱਖੋ। ਸਹੂਲਤ ਲਈ ਅਨੁਵਾਦ: ਦਸਤਖ਼ਤ ਕੀਤਾ ਇਕਰਾਰਨਾਮਾ ਹੀ ਮੰਨਿਆ "
            "ਜਾਂਦਾ ਹੈ।"
        ),
        "not_applies": (
            "ਕੈਲੀਫ਼ੋਰਨੀਆ ਦਾ 3 ਦਿਨਾਂ ਵਿੱਚ ਰੱਦ ਕਰਨ ਦਾ ਹੱਕ (ਸਿਵਲ ਕੋਡ 1784.43) {limit}ਪੁਰਾਣੀਆਂ ਗੱਡੀਆਂ ਉੱਤੇ ਲਾਗੂ ਹੁੰਦਾ ਹੈ। "
            "{why}, ਇਸ ਲਈ ਇਹ ਇੱਥੇ ਲਾਗੂ ਨਹੀਂ ਹੁੰਦਾ। ਦਸਤਖ਼ਤ ਕਰਨ ਤੋਂ ਪਹਿਲਾਂ ਹਰ ਪੰਨਾ ਪੜ੍ਹੋ; ਤੁਸੀਂ ਦਸਤਾਵੇਜ਼ ਪਹਿਲਾਂ ਪੜ੍ਹਨ "
            "ਲਈ ਘਰ ਲੈ ਜਾ ਸਕਦੇ ਹੋ। ਸਹੂਲਤ ਲਈ ਅਨੁਵਾਦ: ਦਸਤਖ਼ਤ ਕੀਤਾ ਇਕਰਾਰਨਾਮਾ ਹੀ ਮੰਨਿਆ ਜਾਂਦਾ ਹੈ।"
        ),
        "limit": "${limit} ਜਾਂ ਇਸ ਤੋਂ ਘੱਟ ਵਿੱਚ ਵਿਕੀਆਂ ",
        "new": "ਇਹ ਗੱਡੀ ਨਵੀਂ ਹੈ",
        "not_covered": "ਇਹ ਖਰੀਦ ਇਸ ਦੇ ਦਾਇਰੇ ਵਿੱਚ ਨਹੀਂ ਆਉਂਦੀ",
    },
}

# English product names live in app.events.schemas.PRODUCT_NAMES; these are the others.
PRODUCT_NAMES: dict[Lang, dict[str, str]] = {
    "es": {"GAP": "GAP (cobertura de deuda)", "VSC": "Contrato de servicio", "TIRE_WHEEL": "Protección de llantas y rines",
           "APPEARANCE": "Protección de pintura y tapicería", "MAINTENANCE": "Mantenimiento prepagado",
           "THEFT": "Disuasivo contra robo"},
    "zh": {"GAP": "GAP（贷款差额保障）", "VSC": "车辆服务合同", "TIRE_WHEEL": "轮胎和轮毂保护", "APPEARANCE": "漆面和内饰保护",
           "MAINTENANCE": "预付保养", "THEFT": "防盗装置"},
    "vi": {"GAP": "GAP (bảo hiểm khoản chênh lệch nợ)", "VSC": "Hợp đồng dịch vụ", "TIRE_WHEEL": "Bảo vệ lốp và vành xe",
           "APPEARANCE": "Bảo vệ sơn và nội thất", "MAINTENANCE": "Bảo dưỡng trả trước", "THEFT": "Thiết bị chống trộm"},
    "ko": {"GAP": "GAP (대출 차액 보장)", "VSC": "서비스 계약", "TIRE_WHEEL": "타이어 및 휠 보호", "APPEARANCE": "도장 및 시트 보호",
           "MAINTENANCE": "선불 정비", "THEFT": "도난 방지 장치"},
    "tl": {"GAP": "GAP (proteksyon sa kulang na utang)", "VSC": "Kontrata ng serbisyo",
           "TIRE_WHEEL": "Proteksyon sa gulong at rim", "APPEARANCE": "Proteksyon sa pintura at tela",
           "MAINTENANCE": "Paunang bayad na maintenance", "THEFT": "Panlaban sa pagnanakaw"},
    "hi": {"GAP": "GAP (लोन अंतर कवर)", "VSC": "सर्विस कॉन्ट्रैक्ट", "TIRE_WHEEL": "टायर और व्हील सुरक्षा",
           "APPEARANCE": "पेंट और सीट-कवर सुरक्षा", "MAINTENANCE": "प्रीपेड मेंटेनेंस", "THEFT": "चोरी से बचाव डिवाइस"},
    "pa": {"GAP": "GAP (ਕਰਜ਼ਾ ਅੰਤਰ ਕਵਰ)", "VSC": "ਸਰਵਿਸ ਇਕਰਾਰਨਾਮਾ", "TIRE_WHEEL": "ਟਾਇਰ ਅਤੇ ਵ੍ਹੀਲ ਸੁਰੱਖਿਆ",
           "APPEARANCE": "ਪੇਂਟ ਅਤੇ ਸੀਟ ਸੁਰੱਖਿਆ", "MAINTENANCE": "ਪ੍ਰੀਪੇਡ ਮੇਂਟੇਨੈਂਸ", "THEFT": "ਚੋਰੀ ਤੋਂ ਬਚਾਅ ਡਿਵਾਈਸ"},
}  # fmt: skip
