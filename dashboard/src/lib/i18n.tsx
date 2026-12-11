// English and Kiswahili for the dashboards (NFR-028). Missing Kiswahili falls back to English.
import { createContext, useContext, useState, type ReactNode } from 'react'

const sw: Record<string, string> = {
  Overview: 'Muhtasari',
  Locations: 'Maeneo',
  Routers: 'Ruta',
  Packages: 'Vifurushi',
  Vouchers: 'Vocha',
  Payments: 'Malipo',
  'Active sessions': 'Wanaotumia sasa',
  'Session history': 'Historia ya matumizi',
  Customers: 'Wateja',
  Reports: 'Ripoti',
  'Merchant account': 'Akaunti ya malipo',
  Staff: 'Wafanyakazi',
  Subscription: 'Usajili',
  Settings: 'Mipangilio',
  Businesses: 'Biashara',
  Transactions: 'Miamala',
  Reconciliation: 'Ulinganisho',
  Plans: 'Mipango ya bei',
  'Audit log': 'Kumbukumbu za ukaguzi',
  'Platform totals': 'Jumla ya jukwaa',
  'Log out': 'Toka',
  'Sign in': 'Ingia',
  'Phone number': 'Namba ya simu',
  Password: 'Nenosiri',
  Save: 'Hifadhi',
  'Save changes': 'Hifadhi mabadiliko',
  Cancel: 'Ghairi',
  Close: 'Funga',
  Loading: 'Inapakia…',
  'Try again': 'Jaribu tena',
  Today: 'Leo',
  'Last 7 days': 'Siku 7 zilizopita',
  Status: 'Hali',
  Name: 'Jina',
  Address: 'Anwani',
  Price: 'Bei',
  Code: 'Namba',
  Package: 'Kifurushi',
  Location: 'Eneo',
  Router: 'Ruta',
  Amount: 'Kiasi',
  When: 'Lini',
  Reference: 'Kumbukumbu',
  Search: 'Tafuta',
  'Load more': 'Onyesha zaidi',
  Add: 'Ongeza',
  Edit: 'Badilisha',
  Remove: 'Ondoa',
  Refund: 'Rudisha pesa',
  Block: 'Zuia',
  Unblock: 'Ondoa zuio',
  Export: 'Pakua',
  'End session': 'Kata muunganisho',
  'Print vouchers': 'Chapisha vocha',
  'New batch': 'Kundi jipya',
  'Add router': 'Ongeza ruta',
  'Add location': 'Ongeza eneo',
  'Wi-Fi page': 'Ukurasa wa Wi-Fi',
  Open: 'Fungua',
  'The Wi-Fi page is what customers see when they join. Buying and connecting work only from inside the hotspot.':
    'Ukurasa wa Wi-Fi ndio wateja wanaouona wanapojiunga. Kununua na kuunganishwa kunafanya kazi ukiwa ndani ya hotspot tu.',
  'Add package': 'Ongeza kifurushi',
  'Add staff': 'Ongeza mfanyakazi',
  Role: 'Wadhifa',
  owner: 'Mmiliki',
  manager: 'Meneja',
  cashier: 'Keshia',
  viewer: 'Mtazamaji',
  online: 'Iko hewani',
  offline: 'Haipo hewani',
  pending_setup: 'Inasubiri kusanidiwa',
  active: 'Hai',
  inactive: 'Imezimwa',
  successful: 'Imefanikiwa',
  failed: 'Imeshindwa',
  pending: 'Inasubiri',
  expired: 'Imeisha muda',
  refunded: 'Imerudishwa',
  available: 'Inapatikana',
  sold: 'Imeuzwa',
  used: 'Imetumika',
  suspended: 'Imesimamishwa',
  'No data for this period.': 'Hakuna taarifa kwa kipindi hiki.',
  'Something went wrong.': 'Kuna tatizo.',
  'Mobile money': 'Pesa kwa simu',
}

type Lang = 'en' | 'sw'
const LanguageContext = createContext<{ lang: Lang; setLang: (lang: Lang) => void }>({
  lang: 'en',
  setLang: () => {},
})

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(() => {
    try {
      return (localStorage.getItem('sh-lang') as Lang) || 'en'
    } catch {
      return 'en'
    }
  })
  const setLang = (next: Lang) => {
    setLangState(next)
    try {
      localStorage.setItem('sh-lang', next)
    } catch {
      /* storage can be unavailable; the choice still applies to this visit */
    }
    document.documentElement.lang = next
  }
  return <LanguageContext.Provider value={{ lang, setLang }}>{children}</LanguageContext.Provider>
}

export function useLang() {
  return useContext(LanguageContext)
}

export function useT() {
  const { lang } = useLang()
  return (text: string) => (lang === 'sw' ? (sw[text] ?? text) : text)
}
