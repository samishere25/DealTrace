/**
 * The customer page in English and Spanish. California's buyers often read Spanish first, so the page, and the text
 * message that carries its link, come in both. The server writes the add-on notes and the 3-day notice in the same
 * language (`?lang=es`); everything else on the page is here.
 */

export type Lang = 'en' | 'es'

export const LANGS: { value: Lang; label: string }[] = [
  { value: 'en', label: 'English' },
  { value: 'es', label: 'Español' },
]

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
} satisfies Record<Lang, Record<string, unknown>>

export type Strings = (typeof TEXT)['en']

/** The language a link asks for (?lang=es), else the phone's own language, else English. */
export function pickLang(search: string, browser: string | undefined): Lang {
  const asked = new URLSearchParams(search).get('lang')
  if (asked === 'en' || asked === 'es') return asked
  return browser?.toLowerCase().startsWith('es') ? 'es' : 'en'
}

/** A date in the page's language: Oct 20, 2026 or 20 de oct de 2026 (Pacific time). */
export function formatDateIn(lang: Lang, iso: string): string {
  return new Intl.DateTimeFormat(lang === 'es' ? 'es-US' : 'en-US', {
    timeZone: 'America/Los_Angeles',
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  }).format(new Date(iso))
}

/** The customer link with its language, so the page opens in the language the buyer reads. */
export function linkWithLang(url: string, lang: Lang): string {
  if (lang === 'en') return url
  return `${url}${url.includes('?') ? '&' : '?'}lang=${lang}`
}

const MESSAGE: Record<Lang, (url: string) => string> = {
  en: (url) => `Here is the summary of your vehicle deal, to read before you sign: ${url}`,
  es: (url) => `Aquí está el resumen de la compra de su vehículo, para leer antes de firmar: ${url}`,
}

/** Opens the phone's own messages app with the link filled in; no text-message service is involved. */
export function smsHref(url: string, lang: Lang): string {
  return `sms:?&body=${encodeURIComponent(MESSAGE[lang](linkWithLang(url, lang)))}`
}

/** Opens WhatsApp with the same message. */
export function whatsAppHref(url: string, lang: Lang): string {
  return `https://wa.me/?text=${encodeURIComponent(MESSAGE[lang](linkWithLang(url, lang)))}`
}
