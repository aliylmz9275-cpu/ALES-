// ALES satır cizgisi (line) SVG ikon seti. Tumu tek sans-serif UI'ya uygun,
// emoji icermeyen, dar boşlukta okunabilir ikonlardir.
// Her ikon: size (varsayilan 20), className, color (varsayilan currentColor).

// Lucide outline icons: 22px, stroke 1.75
export const Icon = ({ name, size = 22, className = '', color, style }) => {
  const Comp = ICONS[name]
  if (!Comp) return null
  return <Comp size={size} className={className} color={color} style={style} />
}

const Svg = ({ children, size = 22, className = '', color, ...rest }) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 24 24"
    fill="none"
    stroke={color || 'currentColor'}
    strokeWidth="1.75"
    strokeLinecap="round"
    strokeLinejoin="round"
    className={className}
    aria-hidden="true"
    {...rest}
  >
    {children}
  </svg>
)

const mk = (name, inner) => {
  ICONS[name] = ({ size = 22, className = '', color }) => (
    <Svg size={size} className={className} color={color}>{inner}</Svg>
  )
}

const ICONS = {}

// sohbet / konsol
mk('terminal', <> <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><polyline points="6 9 12 9 16 15" /></>)
// arama
mk('search', <> <circle cx="11" cy="11" r="8" /><line x1="21" y1="21" x2="16.65" y2="16.65" /></>)
// gorevler / liste
mk('list', <> <line x1="8" y1="6" x2="21" y2="6" /><line x1="8" y1="12" x2="21" y2="12" /><line x1="8" y1="18" x2="21" y2="18" /><line x1="3" y1="6" x2="3.01" y2="6" /><line x1="3" y1="12" x2="3.01" y2="12" /><line x1="3" y1="18" x2="3.01" y2="18" /></>)
// ayarlar (dişli)
mk('settings', <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82-.33l-.06-.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0 0-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82.33l.06.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z" />)
// hesap / kullanici
mk('user', <> <path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2" /><circle cx="12" cy="7" r="4" /></>)
// cikis / isaret (cikis-yon isareti)
mk('signout', <> <path d="M5 3h14v2H5v10h2V7h10V5H5V3z" /><polyline points="15 18 9 12 15 6" /></>)
// kapat / x
mk('close', <> <line x1="18" y1="6" x2="6" y2="18" /><line x1="6" y1="6" x2="18" y2="18" /></>)
// menu (hamburger)
mk('menu', <> <line x1="3" y1="12" x2="21" y2="12" /><line x1="3" y1="6" x2="21" y2="6" /><line x1="3" y1="18" x2="21" y2="18" /></>)
// gonder
mk('send', <> <line x1="22" y1="2" x2="11" y2="13" /><polygon points="22 2 15 22 11 13 2 9" /></>)
// sil
mk('delete', <> <polyline points="3 6 5 6 21 6" /><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" /></>)
// goz / gorunurluk
mk('eye', <> <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" /><circle cx="12" cy="12" r="3" /></>)
// goz kapali
mk('eyeoff', <> <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 7 8 0 8a8 8 0 0 0-2.1-3.76" /><line x1="1" y1="1" x2="23" y2="23" /></>)
// tarih/gecmis
mk('history', <> <circle cx="12" cy="12" r="10" /><line x1="12" y1="6" x2="12" y2="12" /><line x1="12" y1="8" x2="12.01" y2="8" /></>)
// onay / tik
mk('check', <polyline points="20 6 9 17 4 12" />)
// belge / kayit
mk('file', <> <path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z" /><polyline points="13 2 13 9 20 9" /></>)
// yildiz / onemli
mk('star', <polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 14 17.24 12 23 9.82 21.02 7 14.14 2 9.27 8.91 8.26" />)
// duzenle / kalem (yeni sohbet)
mk('edit', <> <path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7" /><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z" /></>)
// mikrofon
mk('mic', <> <path d="M12 2a7 7 0 0 0-7 7v5a7 7 0 0 0 14 0v-5a7 7 0 0 0-7-7z" /><path d="M12 17a3 3 0 0 0 3-3h4a3 3 0 0 0 3-3v-5a3 3 0 0 0-3-3h-4a3 3 0 0 0-3 3v5a3 3 0 0 0 3 3z" /></>)
// ekle / ek (yeni sohbet, ekle butonu)
mk('plus', <> <line x1="12" y1="5" x2="12" y2="19" /><line x1="5" y1="12" x2="19" y2="12" /></>)
// yukari dogru ok (gonder)
mk('up', <> <line x1="12" y1="19" x2="12" y2="5" /><polyline points="5 12 12 5 19 12" /></>)
// asagi dogru ok (sonraya in)
mk('arrowDown', <> <polyline points="6 9 12 15 18 9" /><line x1="12" y1="2" x2="12" y2="18" /></>)
// canli baglanti durumu icin nokta isareti (sade)
mk('dot', <> <circle cx="12" cy="12" r="1" /></>)
// hata / uyari dairesi
mk('alert-circle', <> <circle cx="12" cy="12" r="10" /><line x1="12" y1="8" x2="12" y2="12" /><line x1="12" y1="16" x2="12.01" y2="16" /></>)
// bilgi dairesi
mk('info', <> <circle cx="12" cy="12" r="10" /><line x1="12" y1="16" x2="12.01" y2="16" /><line x1="12" y1="8" x2="12.01" y2="8" /></>)
// sohbet / mesaj kutulari
mk('chat', <> <path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7c-5.8 0-10.4-4.6-10.4-10.4a8.4 8.4 0 0 1 .9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.4 8.4 0 0 1 3.8-.9c.7 0 1.4.1 2.1.3c3.8 1.2 6.5 5.1 6.5 9.6z" /><path d="M3 16l5-.3c.3 0 .5-.1.7-.3L17 7l-4.8 1.2c-.3.1-.5.3-.7.3L3 16z" /></>)
// gezinti / site turu pusulasi
mk('compass', <> <circle cx="12" cy="12" r="10" /><polygon points="12 2 15.5 9 17 9 12 15.5 10 15.5 12 2" /><line x1="12" y1="16" x2="12.01" y2="16" /></>)

export default Icon
