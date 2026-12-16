/**
 * The customer page in eight languages: English, the five California's Civil Code 1632 names for translated consumer
 * contracts (Spanish, Chinese, Tagalog, Vietnamese, Korean), and Hindi and Punjabi. The page and the text message that
 * carries its link come in each. The server writes the add-on notes and the 3-day notice in the same language
 * (`?lang=xx`, backend customer/texts.py); everything else on the page is here. Translations should be checked by a
 * native speaker before real customers see them.
 */

export type Lang = 'en' | 'es' | 'zh' | 'vi' | 'ko' | 'tl' | 'hi' | 'pa'

/** label: the language's own name (what the buyer looks for); english: for staff. */
export const LANGS: { value: Lang; label: string; english: string; locale: string }[] = [
  { value: 'en', label: 'English', english: 'English', locale: 'en-US' },
  { value: 'es', label: 'Español', english: 'Spanish', locale: 'es-US' },
  { value: 'zh', label: '中文', english: 'Chinese', locale: 'zh-CN' },
  { value: 'vi', label: 'Tiếng Việt', english: 'Vietnamese', locale: 'vi-VN' },
  { value: 'ko', label: '한국어', english: 'Korean', locale: 'ko-KR' },
  { value: 'tl', label: 'Tagalog', english: 'Tagalog', locale: 'fil-PH' },
  { value: 'hi', label: 'हिन्दी', english: 'Hindi', locale: 'hi-IN' },
  { value: 'pa', label: 'ਪੰਜਾਬੀ', english: 'Punjabi', locale: 'pa-IN' },
]

function isLang(v: string | null | undefined): v is Lang {
  return LANGS.some((l) => l.value === v)
}

export const TEXT = {
  en: {
    title: 'Your deal summary',
    loading: 'Loading your deal',
    gone: 'This link has expired or was turned off. Ask the dealer for a new one.',
    failed: 'We could not load your deal. Check your connection and try again.',
    retry: 'Try again',
    preparedFor: (who: string) => `Prepared for ${who}`,
    yourVehicle: 'Your vehicle',
    newVehicle: 'New vehicle',
    usedVehicle: 'Used vehicle',
    payments: 'Your payments',
    monthly: 'Monthly payment',
    count: 'Number of payments',
    months: (n: number) => `${n} months`,
    apr: 'APR (yearly interest rate)',
    total: 'Total of all payments',
    cash: 'Cash price of the vehicle',
    down: 'Down payment',
    borrowed: 'Amount borrowed',
    notSet: 'Not set',
    addOns: 'Add-on products',
    noAddOns: 'No add-on products are in this deal.',
    addOnHelp: 'You can buy the vehicle without any add-on. If you do not want one, ask the dealer to remove it before you sign.',
    cancel: '3-day right to cancel',
    contact: 'Questions? Contact the dealer',
    license: (n: string) => `Dealer license ${n}`,
    askFor: (ref: string) => `Ask for the finance office and give the reference ${ref}.`,
    footer: (until: string) =>
      `This page is a summary to help you read your contract. The signed contract is what counts. This link works until ${until}. Sample data from a demo.`,
    language: 'Language',
  },
  es: {
    title: 'Resumen de su compra',
    loading: 'Cargando su compra',
    gone: 'Este enlace venció o fue desactivado. Pida uno nuevo al concesionario.',
    failed: 'No pudimos cargar su compra. Revise su conexión e intente de nuevo.',
    retry: 'Intentar de nuevo',
    preparedFor: (who: string) => `Preparado para ${who}`,
    yourVehicle: 'Su vehículo',
    newVehicle: 'Vehículo nuevo',
    usedVehicle: 'Vehículo usado',
    payments: 'Sus pagos',
    monthly: 'Pago mensual',
    count: 'Número de pagos',
    months: (n: number) => `${n} meses`,
    apr: 'APR (tasa de interés anual)',
    total: 'Total de todos los pagos',
    cash: 'Precio de contado del vehículo',
    down: 'Pago inicial',
    borrowed: 'Monto financiado',
    notSet: 'Sin definir',
    addOns: 'Productos adicionales',
    noAddOns: 'Esta compra no tiene productos adicionales.',
    addOnHelp:
      'Puede comprar el vehículo sin ningún producto adicional. Si no quiere alguno, pida al concesionario que lo quite antes de firmar.',
    cancel: 'Derecho a cancelar en 3 días',
    contact: '¿Preguntas? Contacte al concesionario',
    license: (n: string) => `Licencia del concesionario ${n}`,
    askFor: (ref: string) => `Pregunte por la oficina de financiamiento y dé la referencia ${ref}.`,
    footer: (until: string) =>
      `Esta página es un resumen para ayudarle a leer su contrato. Lo que cuenta es el contrato firmado. Este enlace funciona hasta el ${until}. Datos de ejemplo de una demostración.`,
    language: 'Idioma',
  },
  zh: {
    title: '您的购车交易摘要',
    loading: '正在加载您的交易',
    gone: '此链接已过期或已被关闭。请向经销商索取新链接。',
    failed: '无法加载您的交易。请检查网络连接后重试。',
    retry: '重试',
    preparedFor: (who: string) => `为 ${who} 准备`,
    yourVehicle: '您的车辆',
    newVehicle: '新车',
    usedVehicle: '二手车',
    payments: '您的付款',
    monthly: '每月还款额',
    count: '还款期数',
    months: (n: number) => `${n} 个月`,
    apr: 'APR（年利率）',
    total: '所有还款总额',
    cash: '车辆现金价格',
    down: '首付款',
    borrowed: '贷款金额',
    notSet: '未设定',
    addOns: '附加产品',
    noAddOns: '此交易不含附加产品。',
    addOnHelp: '您可以不购买任何附加产品而购买车辆。如果您不需要某项产品，请在签字前要求经销商将其删除。',
    cancel: '3 天取消权',
    contact: '有疑问？请联系经销商',
    license: (n: string) => `经销商执照号 ${n}`,
    askFor: (ref: string) => `请找财务办公室，并提供参考编号 ${ref}。`,
    footer: (until: string) => `本页面是帮助您阅读合同的摘要，以签署的合同为准。此链接有效期至 ${until}。演示用示例数据。`,
    language: '语言',
  },
  vi: {
    title: 'Tóm tắt giao dịch mua xe của bạn',
    loading: 'Đang tải giao dịch của bạn',
    gone: 'Liên kết này đã hết hạn hoặc đã bị tắt. Hãy xin đại lý một liên kết mới.',
    failed: 'Chúng tôi không thể tải giao dịch của bạn. Hãy kiểm tra kết nối và thử lại.',
    retry: 'Thử lại',
    preparedFor: (who: string) => `Chuẩn bị cho ${who}`,
    yourVehicle: 'Xe của bạn',
    newVehicle: 'Xe mới',
    usedVehicle: 'Xe đã qua sử dụng',
    payments: 'Các khoản thanh toán của bạn',
    monthly: 'Tiền trả hàng tháng',
    count: 'Số lần thanh toán',
    months: (n: number) => `${n} tháng`,
    apr: 'APR (lãi suất hàng năm)',
    total: 'Tổng số tiền phải trả',
    cash: 'Giá xe trả tiền mặt',
    down: 'Tiền trả trước',
    borrowed: 'Số tiền vay',
    notSet: 'Chưa có',
    addOns: 'Sản phẩm mua thêm',
    noAddOns: 'Giao dịch này không có sản phẩm mua thêm.',
    addOnHelp:
      'Bạn có thể mua xe mà không cần sản phẩm mua thêm nào. Nếu bạn không muốn một sản phẩm, hãy yêu cầu đại lý bỏ nó ra trước khi ký.',
    cancel: 'Quyền hủy trong 3 ngày',
    contact: 'Có câu hỏi? Liên hệ đại lý',
    license: (n: string) => `Giấy phép đại lý ${n}`,
    askFor: (ref: string) => `Hãy hỏi gặp phòng tài chính và đưa mã tham chiếu ${ref}.`,
    footer: (until: string) =>
      `Trang này là bản tóm tắt để giúp bạn đọc hợp đồng. Hợp đồng đã ký mới là căn cứ. Liên kết này có hiệu lực đến ${until}. Dữ liệu mẫu từ một bản demo.`,
    language: 'Ngôn ngữ',
  },
  ko: {
    title: '구매 거래 요약',
    loading: '거래 정보를 불러오는 중',
    gone: '이 링크는 만료되었거나 비활성화되었습니다. 딜러에게 새 링크를 요청하세요.',
    failed: '거래 정보를 불러오지 못했습니다. 연결을 확인하고 다시 시도하세요.',
    retry: '다시 시도',
    preparedFor: (who: string) => `${who} 님을 위한 요약`,
    yourVehicle: '고객님의 차량',
    newVehicle: '신차',
    usedVehicle: '중고차',
    payments: '납부 내역',
    monthly: '월 납부액',
    count: '납부 횟수',
    months: (n: number) => `${n}개월`,
    apr: 'APR (연이율)',
    total: '총 납부액',
    cash: '차량 현금 가격',
    down: '계약금',
    borrowed: '대출 금액',
    notSet: '미정',
    addOns: '추가 상품',
    noAddOns: '이 거래에는 추가 상품이 없습니다.',
    addOnHelp: '추가 상품 없이도 차량을 구매할 수 있습니다. 원하지 않는 상품이 있으면 서명하기 전에 딜러에게 빼 달라고 요청하세요.',
    cancel: '3일 내 취소 권리',
    contact: '문의 사항은 딜러에게 연락하세요',
    license: (n: string) => `딜러 면허 번호 ${n}`,
    askFor: (ref: string) => `금융 담당 부서를 찾아 참조 번호 ${ref}을(를) 알려 주세요.`,
    footer: (until: string) =>
      `이 페이지는 계약서를 읽는 데 도움을 드리기 위한 요약입니다. 서명한 계약서가 기준입니다. 이 링크는 ${until}까지 유효합니다. 데모용 샘플 데이터입니다.`,
    language: '언어',
  },
  tl: {
    title: 'Buod ng iyong deal',
    loading: 'Kinukuha ang iyong deal',
    gone: 'Nag-expire na o pinatay ang link na ito. Humingi ng bago sa dealer.',
    failed: 'Hindi namin ma-load ang iyong deal. Suriin ang iyong koneksyon at subukang muli.',
    retry: 'Subukang muli',
    preparedFor: (who: string) => `Inihanda para kay ${who}`,
    yourVehicle: 'Ang iyong sasakyan',
    newVehicle: 'Bagong sasakyan',
    usedVehicle: 'Segunda-manong sasakyan',
    payments: 'Ang iyong mga bayad',
    monthly: 'Buwanang hulog',
    count: 'Bilang ng mga hulog',
    months: (n: number) => `${n} buwan`,
    apr: 'APR (taunang interes)',
    total: 'Kabuuan ng lahat ng hulog',
    cash: 'Cash na presyo ng sasakyan',
    down: 'Paunang bayad (down payment)',
    borrowed: 'Halagang inutang',
    notSet: 'Wala pa',
    addOns: 'Mga dagdag na produkto',
    noAddOns: 'Walang dagdag na produkto sa deal na ito.',
    addOnHelp:
      'Maaari mong bilhin ang sasakyan nang walang anumang dagdag na produkto. Kung ayaw mo ng isa, hilingin sa dealer na alisin ito bago ka pumirma.',
    cancel: 'Karapatang magkansela sa loob ng 3 araw',
    contact: 'May tanong? Makipag-ugnayan sa dealer',
    license: (n: string) => `Lisensya ng dealer ${n}`,
    askFor: (ref: string) => `Hanapin ang finance office at ibigay ang reference na ${ref}.`,
    footer: (until: string) =>
      `Ang pahinang ito ay buod para tulungan kang basahin ang iyong kontrata. Ang nilagdaang kontrata ang masusunod. Gumagana ang link na ito hanggang ${until}. Sample na data mula sa isang demo.`,
    language: 'Wika',
  },
  hi: {
    title: 'आपकी डील का सारांश',
    loading: 'आपकी डील लोड हो रही है',
    gone: 'यह लिंक समाप्त हो गया है या बंद कर दिया गया है। डीलर से नया लिंक माँगें।',
    failed: 'हम आपकी डील लोड नहीं कर सके। अपना कनेक्शन जाँचें और फिर से कोशिश करें।',
    retry: 'फिर से कोशिश करें',
    preparedFor: (who: string) => `${who} के लिए तैयार`,
    yourVehicle: 'आपकी गाड़ी',
    newVehicle: 'नई गाड़ी',
    usedVehicle: 'पुरानी (यूज़्ड) गाड़ी',
    payments: 'आपके भुगतान',
    monthly: 'मासिक किस्त',
    count: 'किस्तों की संख्या',
    months: (n: number) => `${n} महीने`,
    apr: 'APR (सालाना ब्याज दर)',
    total: 'सभी किस्तों का कुल योग',
    cash: 'गाड़ी की नकद कीमत',
    down: 'डाउन पेमेंट (शुरुआती भुगतान)',
    borrowed: 'उधार ली गई राशि',
    notSet: 'तय नहीं',
    addOns: 'ऐड-ऑन प्रोडक्ट',
    noAddOns: 'इस डील में कोई ऐड-ऑन प्रोडक्ट नहीं है।',
    addOnHelp: 'आप कोई भी ऐड-ऑन लिए बिना गाड़ी खरीद सकते हैं। अगर आपको कोई ऐड-ऑन नहीं चाहिए, तो साइन करने से पहले डीलर से उसे हटाने को कहें।',
    cancel: '3 दिन में रद्द करने का अधिकार',
    contact: 'कोई सवाल? डीलर से संपर्क करें',
    license: (n: string) => `डीलर लाइसेंस ${n}`,
    askFor: (ref: string) => `फ़ाइनेंस ऑफ़िस के बारे में पूछें और रेफ़रेंस ${ref} बताएँ।`,
    footer: (until: string) =>
      `यह पेज आपका कॉन्ट्रैक्ट पढ़ने में मदद के लिए एक सारांश है। साइन किया हुआ कॉन्ट्रैक्ट ही मान्य है। यह लिंक ${until} तक काम करेगा। डेमो का सैंपल डेटा।`,
    language: 'भाषा',
  },
  pa: {
    title: 'ਤੁਹਾਡੀ ਡੀਲ ਦਾ ਸਾਰ',
    loading: 'ਤੁਹਾਡੀ ਡੀਲ ਲੋਡ ਹੋ ਰਹੀ ਹੈ',
    gone: 'ਇਹ ਲਿੰਕ ਖ਼ਤਮ ਹੋ ਗਿਆ ਹੈ ਜਾਂ ਬੰਦ ਕਰ ਦਿੱਤਾ ਗਿਆ ਹੈ। ਡੀਲਰ ਤੋਂ ਨਵਾਂ ਲਿੰਕ ਮੰਗੋ।',
    failed: 'ਅਸੀਂ ਤੁਹਾਡੀ ਡੀਲ ਲੋਡ ਨਹੀਂ ਕਰ ਸਕੇ। ਆਪਣਾ ਕਨੈਕਸ਼ਨ ਜਾਂਚੋ ਅਤੇ ਦੁਬਾਰਾ ਕੋਸ਼ਿਸ਼ ਕਰੋ।',
    retry: 'ਦੁਬਾਰਾ ਕੋਸ਼ਿਸ਼ ਕਰੋ',
    preparedFor: (who: string) => `${who} ਲਈ ਤਿਆਰ ਕੀਤਾ`,
    yourVehicle: 'ਤੁਹਾਡੀ ਗੱਡੀ',
    newVehicle: 'ਨਵੀਂ ਗੱਡੀ',
    usedVehicle: 'ਪੁਰਾਣੀ (ਯੂਜ਼ਡ) ਗੱਡੀ',
    payments: 'ਤੁਹਾਡੇ ਭੁਗਤਾਨ',
    monthly: 'ਮਹੀਨਾਵਾਰ ਕਿਸ਼ਤ',
    count: 'ਕਿਸ਼ਤਾਂ ਦੀ ਗਿਣਤੀ',
    months: (n: number) => `${n} ਮਹੀਨੇ`,
    apr: 'APR (ਸਾਲਾਨਾ ਵਿਆਜ ਦਰ)',
    total: 'ਸਾਰੀਆਂ ਕਿਸ਼ਤਾਂ ਦਾ ਕੁੱਲ ਜੋੜ',
    cash: 'ਗੱਡੀ ਦੀ ਨਕਦ ਕੀਮਤ',
    down: 'ਡਾਊਨ ਪੇਮੈਂਟ (ਸ਼ੁਰੂਆਤੀ ਭੁਗਤਾਨ)',
    borrowed: 'ਉਧਾਰ ਲਈ ਰਕਮ',
    notSet: 'ਤੈਅ ਨਹੀਂ',
    addOns: 'ਐਡ-ਆਨ ਉਤਪਾਦ',
    noAddOns: 'ਇਸ ਡੀਲ ਵਿੱਚ ਕੋਈ ਐਡ-ਆਨ ਉਤਪਾਦ ਨਹੀਂ ਹੈ।',
    addOnHelp:
      'ਤੁਸੀਂ ਕੋਈ ਵੀ ਐਡ-ਆਨ ਲਏ ਬਿਨਾਂ ਗੱਡੀ ਖਰੀਦ ਸਕਦੇ ਹੋ। ਜੇ ਤੁਹਾਨੂੰ ਕੋਈ ਐਡ-ਆਨ ਨਹੀਂ ਚਾਹੀਦਾ, ਤਾਂ ਦਸਤਖ਼ਤ ਕਰਨ ਤੋਂ ਪਹਿਲਾਂ ਡੀਲਰ ਨੂੰ ਉਸ ਨੂੰ ਹਟਾਉਣ ਲਈ ਕਹੋ।',
    cancel: '3 ਦਿਨਾਂ ਵਿੱਚ ਰੱਦ ਕਰਨ ਦਾ ਹੱਕ',
    contact: 'ਕੋਈ ਸਵਾਲ? ਡੀਲਰ ਨਾਲ ਸੰਪਰਕ ਕਰੋ',
    license: (n: string) => `ਡੀਲਰ ਲਾਇਸੈਂਸ ${n}`,
    askFor: (ref: string) => `ਫ਼ਾਇਨੈਂਸ ਦਫ਼ਤਰ ਬਾਰੇ ਪੁੱਛੋ ਅਤੇ ਹਵਾਲਾ ਨੰਬਰ ${ref} ਦੱਸੋ।`,
    footer: (until: string) =>
      `ਇਹ ਪੰਨਾ ਤੁਹਾਡਾ ਇਕਰਾਰਨਾਮਾ ਪੜ੍ਹਨ ਵਿੱਚ ਮਦਦ ਲਈ ਇੱਕ ਸਾਰ ਹੈ। ਦਸਤਖ਼ਤ ਕੀਤਾ ਇਕਰਾਰਨਾਮਾ ਹੀ ਮੰਨਿਆ ਜਾਂਦਾ ਹੈ। ਇਹ ਲਿੰਕ ${until} ਤੱਕ ਕੰਮ ਕਰੇਗਾ। ਡੈਮੋ ਦਾ ਨਮੂਨਾ ਡੇਟਾ।`,
    language: 'ਭਾਸ਼ਾ',
  },
} satisfies Record<Lang, Record<string, unknown>>

export type Strings = (typeof TEXT)['en']

/** The language a link asks for (?lang=hi), else the phone's own language, else English. */
export function pickLang(search: string, browser: string | undefined): Lang {
  const asked = new URLSearchParams(search).get('lang')
  if (isLang(asked)) return asked
  const base = browser?.toLowerCase().split('-')[0]
  if (base === 'fil') return 'tl'
  return isLang(base) ? base : 'en'
}

// Browsers ship no Punjabi month names (Intl prints "2027 M01 15"), so the page spells them out.
const PA_MONTHS = ['ਜਨਵਰੀ', 'ਫ਼ਰਵਰੀ', 'ਮਾਰਚ', 'ਅਪ੍ਰੈਲ', 'ਮਈ', 'ਜੂਨ', 'ਜੁਲਾਈ', 'ਅਗਸਤ', 'ਸਤੰਬਰ', 'ਅਕਤੂਬਰ', 'ਨਵੰਬਰ', 'ਦਸੰਬਰ']

/** A date in the page's language: Oct 20, 2026 or 20 de oct de 2026 (Pacific time). */
export function formatDateIn(lang: Lang, iso: string): string {
  const options = { timeZone: 'America/Los_Angeles', year: 'numeric', month: 'short', day: 'numeric' } as const
  if (lang === 'pa') {
    const parts = new Intl.DateTimeFormat('en-US', { ...options, month: 'numeric' }).formatToParts(new Date(iso))
    const part = (type: Intl.DateTimeFormatPartTypes) => parts.find((x) => x.type === type)?.value ?? ''
    return `${part('day')} ${PA_MONTHS[Number(part('month')) - 1] ?? ''} ${part('year')}`
  }
  return new Intl.DateTimeFormat(LANGS.find((l) => l.value === lang)?.locale ?? 'en-US', options).format(new Date(iso))
}

/** The customer link with its language, so the page opens in the language the buyer reads. */
export function linkWithLang(url: string, lang: Lang): string {
  if (lang === 'en') return url
  return `${url}${url.includes('?') ? '&' : '?'}lang=${lang}`
}

const MESSAGE: Record<Lang, (url: string) => string> = {
  en: (url) => `Here is the summary of your vehicle deal, to read before you sign: ${url}`,
  es: (url) => `Aquí está el resumen de la compra de su vehículo, para leer antes de firmar: ${url}`,
  zh: (url) => `这是您购车交易的摘要，请在签字前阅读：${url}`,
  vi: (url) => `Đây là bản tóm tắt giao dịch mua xe của bạn, hãy đọc trước khi ký: ${url}`,
  ko: (url) => `서명하기 전에 읽어 보실 차량 구매 거래 요약입니다: ${url}`,
  tl: (url) => `Narito ang buod ng iyong deal sa sasakyan, basahin bago ka pumirma: ${url}`,
  hi: (url) => `यह आपकी गाड़ी की डील का सारांश है, साइन करने से पहले पढ़ें: ${url}`,
  pa: (url) => `ਇਹ ਤੁਹਾਡੀ ਗੱਡੀ ਦੀ ਡੀਲ ਦਾ ਸਾਰ ਹੈ, ਦਸਤਖ਼ਤ ਕਰਨ ਤੋਂ ਪਹਿਲਾਂ ਪੜ੍ਹੋ: ${url}`,
}

/** Opens the phone's own messages app with the link filled in; no text-message service is involved. */
export function smsHref(url: string, lang: Lang): string {
  return `sms:?&body=${encodeURIComponent(MESSAGE[lang](linkWithLang(url, lang)))}`
}

/** Opens WhatsApp with the same message. */
export function whatsAppHref(url: string, lang: Lang): string {
  return `https://wa.me/?text=${encodeURIComponent(MESSAGE[lang](linkWithLang(url, lang)))}`
}
