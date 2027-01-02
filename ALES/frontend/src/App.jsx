import { useState, useEffect, useRef, useCallback } from 'react'
import Icon from './icons'

const isElectron = typeof window !== 'undefined' && window.ales?.isElectron
const isLocalDev = typeof window !== 'undefined' && window.location.port === '5173'
const isCloud = typeof window !== 'undefined' && window.location.protocol !== 'file:' && !isElectron && !isLocalDev
const backendHost = (typeof window !== 'undefined' && window.location.hostname) || 'localhost'
const API_URL = isCloud ? window.location.origin : `http://${backendHost}:8000`
const WS_URL = isCloud ? window.location.origin.replace(/^http/, 'ws') + '/ws' : `ws://${backendHost}:8000/ws`

const ACCESS_CODE_KEY = 'ales_access_code'
const CONV_STORAGE_KEY = 'ales_conversations_v2'
const DEFAULT_CONV_TITLE = 'Yeni sohbet'

const getGreeting = () => {
  const h = new Date().getHours()
  if (h < 12) return 'Günaydın'
  if (h < 18) return 'Tünaydın'
  return 'İyi akşamlar'
}

async function authFetch(url, opts = {}) {
  const token = typeof localStorage !== 'undefined' ? localStorage.getItem('ales_token') : null
  const res = await fetch(url, { ...opts, headers: { ...(opts.headers || {}), ...(token ? { Authorization: `Bearer ${token}` } : {}) } })
  if (res.status === 401) {
    try {
      localStorage.removeItem('ales_token')
      localStorage.removeItem(ACCESS_CODE_KEY)
    } catch {}
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new Event('ales-unauthorized'))
    }
  }
  return res
}

// Safe markdown rendering - minimal subset, no HTML passthrough
function renderMarkdown(text) {
  if (!text) return ''
  const escaped = text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;')
  let html = escaped.replace(/```(\w+)?\n([\s\S]*?)```/g, (_, lang, code) =>
    `<pre class="md-code-block"><code class="language-${lang || ''}">${code}</code></pre>`
  )
  html = html.replace(/`([^`]+)`/g, '<code class="md-inline-code">$1</code>')
  html = html.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
  html = html.replace(/__([^_]+)__/g, '<strong>$1</strong>')
  html = html.replace(/\*([^*]+)\*/g, '<em>$1</em>')
  // '_..._' emphasis would snake_case (e.g. max_tokens) — *...* already covers italic.
  html = html.replace(/~~([^~]+)~~/g, '<del>$1</del>')
  html = html.replace(/^### (.*$)/gm, '<h3>$1</h3>')
  html = html.replace(/^## (.*$)/gm, '<h2>$1</h2>')
  html = html.replace(/^# (.*$)/gm, '<h1>$1</h1>')
// only http(s) links become clickable; other schemes (javascript:, data:) stay plain text — XSS guard
  html = html.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_, text, url) => /^https?:\/\//i.test(url) ? `<a href="${url}" target="_blank" rel="noopener noreferrer">${text}</a>` : text)
  html = html.replace(/\n/g, '<br>')
  return html
}

// ─── Toast notification ───────────────────────────────────────────────
function Toast({ open, message, type = 'info', onClose }) {
  if (!open) return null
  const colors = {
    success: { bg: 'var(--accent)', text: '#fff' },
    error: { bg: 'var(--red)', text: '#fff' },
    info: { bg: 'var(--surface-elevated)', text: 'var(--text)' },
  }
  const c = colors[type] || colors.info
  return (
    <div className="sd-toast" style={{ background: c.bg, color: c.text }}>
      {message}
      <button className="sd-toast-close" onClick={onClose} aria-label="Kapat">×</button>
    </div>
  )
}

// ─── LOGIN SCREEN ────────────────────────────────────────────────
function LoginScreen({ onAuthenticated }) {
  const [mode, setMode] = useState('login')
  const [accessCode, setAccessCode] = useState('')
  const [name, setName] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const handleLogin = async (e) => {
    e.preventDefault()
    const code = accessCode.trim()
    if (!code) { setError('Erişim kodunu girin.'); return }
    setLoading(true); setError('')
    try {
      const res = await authFetch(`${API_URL}/api/auth/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ access_code: code })
      })
      const data = await res.json()
      if (res.ok && (data.success || data.ok)) {
        localStorage.setItem(ACCESS_CODE_KEY, code)
        if (data.token) localStorage.setItem('ales_token', data.token)
        onAuthenticated({ access_code: code, name: data.profile_name || data.name || `Profil_${code}` })
      } else {
        setError(data.error || 'Geçersiz erişim kodu.')
      }
    } catch { setError('Sunucuya bağlanılamadı.') }
    finally { setLoading(false) }
  }

  const handleRegister = async (e) => {
    e.preventDefault()
    const code = accessCode.trim()
    const n = name.trim()
    if (!code) { setError('Erişim kodunu girin.'); return }
    if (code.length < 4) { setError('Erişim kodu en az 4 karakter olmalı.'); return }
    if (!n) { setError('İsim giriniz.'); return }
    setLoading(true); setError('')
    try {
      const res = await authFetch(`${API_URL}/api/auth/register`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ access_code: code, name: n, keys: {} })
      })
      const data = await res.json()
      if (res.ok && data.success) {
        localStorage.setItem(ACCESS_CODE_KEY, code)
        if (data.token) localStorage.setItem('ales_token', data.token)
        onAuthenticated({ access_code: code, name: data.profile_name || n })
      } else {
        setError(data.error || 'Kayıt başarısız.')
      }
    } catch { setError('Sunucuya bağlanılamadı.') }
    finally { setLoading(false) }
  }

  return (
    <div className="sd-login">
      <form className="sd-login-panel" onSubmit={mode === 'login' ? handleLogin : handleRegister}>
        <div className="sd-login-mark">A</div>
        <div className="sd-login-title">ALES</div>
        <div className="sd-login-sub">
          {mode === 'login' ? 'Erişim kodunuzla giriş yapın.' : 'Yeni erişim kodu oluşturun.'}
        </div>
        <div className="form-group">
          <label className="form-label">Erişim kodu</label>
          <input className="sd-input" type="password" placeholder="Erişim kodunuz..."
            value={accessCode} onChange={e => setAccessCode(e.target.value)} autoFocus />
        </div>
        {mode === 'register' && (
          <div className="form-group">
            <label className="form-label">İsim</label>
            <input className="sd-input" type="text" placeholder="İsminiz..."
              value={name} onChange={e => setName(e.target.value)} />
          </div>
        )}
        {error && <div className="sd-badge-error">{error}</div>}
        <button type="submit" className="sd-btn sd-btn-primary" disabled={loading} style={{ width: '100%' }}>
          {loading ? 'İşlem yapılıyor…' : mode === 'login' ? 'Giriş yap' : 'Kod oluştur'}
        </button>
        <button type="button" className="sd-btn sd-btn-ghost" onClick={() => { setMode(mode === 'login' ? 'register' : 'login'); setError('') }}
          style={{ width: '100%', marginTop: 8 }}>
          {mode === 'login' ? 'Yeni hesap oluştur' : 'Zaten bir kodun var mı? Giriş yapın'}
        </button>
      </form>
    </div>
  )
}

// ─── SETTINGS (full screen) ──────────────────────────────────────
function SettingsModal({ accessCode, onClose, selectedModel, models, onRefreshModels }) {
  const [showKey, setShowKey] = useState({})
  const [saving, setSaving] = useState(false)
  const [loading, setLoading] = useState(true)
  const [toast, setToast] = useState(null)
  const [theme, setTheme] = useState(localStorage.getItem('ales_theme') || (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'))
  const [providers, setProviders] = useState([
    { id: 'groq', name: 'Groq', key: 'groq_key', placeholder: 'gsk_...' },
    { id: 'gemini', name: 'Gemini', key: 'gemini_key', placeholder: 'AIza...' },
    { id: 'nvidia', name: 'NVIDIA', key: 'nvidia_key', placeholder: 'nvapi-...' },
  ])
  const [keys, setKeys] = useState({ groq_key:'', gemini_key:'', nvidia_key:'' })
  const keysRef = useRef(keys)
  keysRef.current = keys
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [currentModel, setCurrentModel] = useState('')
  const [testResults, setTestResults] = useState([])
  const [testing, setTesting] = useState(false)
  const [personaText, setPersonaText] = useState('')
  const [personaEnabled, setPersonaEnabled] = useState(false)
  const [personaChars, setPersonaChars] = useState(0)
  const [personaSaving, setPersonaSaving] = useState(false)
  const [editingProfile, setEditingProfile] = useState(false)
  const [profileName, setProfileName] = useState('')
  const [profileSaving, setProfileSaving] = useState(false)

  useEffect(() => {
    const el = document.documentElement
    el.classList.remove('theme-dark', 'theme-light')
    el.classList.add(`theme-${theme}`)
  }, [theme])

  const loadKeys = useCallback(async () => {
    try {
      const res = await authFetch(`${API_URL}/api/profile/me`, {
        method: 'GET', headers: { 'Content-Type': 'application/json' }
      })
      const data = await res.json()
      if (res.ok && data.success && data.keys) {
        const next = { ...keysRef.current }
        Object.keys(next).forEach(k => {
          if (data.keys[k] !== undefined) next[k] = data.keys[k] || ''
        })
        setKeys(next)
        setToast({ message: 'API anahtarları yüklendi.', type: 'success' })
      }
    } catch {}

    // Load custom system prompt (kisiilik / sistem istedi)
    try {
      const pres = await authFetch(`${API_URL}/api/persona`, {
        method: 'GET', headers: { 'Content-Type': 'application/json' }
      })
      const pd = await pres.json()
      if (pres.ok && pd.success) {
        setPersonaText(pd.text || '')
        setPersonaEnabled(!!pd.enabled)
        setPersonaChars(pd.chars || 0)
      }
    } catch {}
    finally { setLoading(false) }
  }, [])

  useEffect(() => {
    loadKeys()
  }, [loadKeys])

  // Gorunce modeli: baslangicta ve her durumda tanimli olmali.
  useEffect(() => {
    let ignored = false
    const loadCurrentModel = async () => {
      try {
        const mres = await authFetch(`${API_URL}/api/models/current`, {
          method: 'GET', headers: { 'Content-Type': 'application/json' }
        })
        const mdata = await mres.json()
        if (!ignored && mres.ok && mdata.success && mdata.current) {
          const first = Object.values(mdata.current)[0]
          setCurrentModel(first || '')
        }
      } catch { if (!ignored) setCurrentModel('') }
    }
    loadCurrentModel()
    return () => { ignored = true }
  }, [])

  const runConnectionTest = async () => {
    setTesting(true)
    setTestResults([])
    const attempts = 2
    for (let attempt = 0; attempt < attempts; attempt++) {
      try {
        const ctrl = new AbortController()
        const timeoutId = setTimeout(() => ctrl.abort(), 25000)
        const res = await authFetch(`${API_URL}/api/models/test-connection`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          signal: ctrl.signal
        })
        clearTimeout(timeoutId)
        const data = await res.json()
        setTestResults((data && data.results) || [])
        if (!res.ok) {
          setToast({ message: data.error || 'Bağlantı testi başarısız.', type: 'error' })
        } else {
          const okCount = (data.results || []).filter(r => r.ok).length
          setToast({ message: `${okCount}/${data.results.length} sağlayıcı yanıt verdi.`, type: 'success' })
        }
        break
      } catch (err) {
        if (attempt === attempts - 1) {
          setTestResults([{ provider: '-', model: '-', ok: false, status: null, error: 'Sunucuya bağlanılamadı.' }])
          setToast({ message: 'Sunucuya bağlanılamadı (internet veya sunucu sorunu).', type: 'error' })
        }
        // brief pause before retry
        await new Promise(r => setTimeout(r, 1500))
      }
    }
    setTesting(false)
  }

  const handleSave = async (e) => {
    e.preventDefault(); setSaving(true)
    try {
      const nonEmpty = {}
      Object.entries(keys).forEach(([k, v]) => { if (v.trim()) nonEmpty[k] = v.trim() })
      if (accessCode && Object.keys(nonEmpty).length > 0) {
        const res = await authFetch(`${API_URL}/api/profile/save`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ access_code: accessCode, keys: nonEmpty })
        })
        const data = await res.json()
        if (res.ok && data.success) {
          setToast({ message: 'API anahtarları kaydedildi.', type: 'success' })
        } else {
          setToast({ message: data.error || 'Kaydetme başarısız.', type: 'error' })
        }
      }
    } catch { setToast({ message: 'Sunucuya bağlanılamadı.', type: 'error' }) }
    finally { setSaving(false) }
  }

  const handleSaveProfile = async (e) => {
    e.preventDefault(); setProfileSaving(true)
    try {
      const res = await authFetch(`${API_URL}/api/profile/save`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ access_code: accessCode, name: profileName.trim() || accessCode })
      })
      const data = await res.json()
      if (res.ok && data.success) {
        setEditingProfile(false)
        setToast({ message: 'Profil güncellendi.', type: 'success' })
      } else {
        setToast({ message: data.error || 'Profil güncellenemedi.', type: 'error' })
      }
    } catch { setToast({ message: 'Sunucuya bağlanılamadı.', type: 'error' }) }
    finally { setProfileSaving(false) }
  }

  const handlePersonaSave = async () => {
    setPersonaSaving(true)
    try {
      const res = await authFetch(`${API_URL}/api/persona`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: personaText, enabled: personaEnabled })
      })
      const d = await res.json()
      if (res.ok && d.success) {
        setPersonaChars(d.chars || 0)
        setToast({ message: 'Sistem istedi kaydedildi.', type: 'success' })
      } else {
        setToast({ message: d.error || 'Kaydetme başarısız.', type: 'error' })
      }
    } catch { setToast({ message: 'Sunucuya baglanilamadi.', type: 'error' }) }
    finally { setPersonaSaving(false) }
  }

  const handleDeleteProfile = async () => {
    if (!window.confirm('Profili silmek istediğinize emin misiniz? Bu işlem geri alınamaz.')) return
    try {
      const res = await authFetch(`${API_URL}/api/profile/delete`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ access_code: accessCode })
      })
      const data = await res.json()
      if (res.ok && data.success) {
        localStorage.removeItem(ACCESS_CODE_KEY)
        window.location.reload()
      } else {
        setToast({ message: data.error || 'Silme başarısız.', type: 'error' })
      }
    } catch { setToast({ message: 'Sunucuya bağlanılamadı.', type: 'error' }) }
  }

  return (
    <div className="sd-settings-screen">
      <div className="sd-settings-header">
        <button className="sd-btn sd-btn-ghost" onClick={onClose} style={{ padding: '6px 10px' }} aria-label="Kapat">
          <Icon name="close" size={18} />
        </button>
        <div className="sd-settings-title">Ayarlar</div>
      </div>
      <div className="sd-settings-list">
        {/* Profile */}
        <div className="sd-settings-section">
          <div className="sd-settings-item" style={{ cursor: 'default' }}>
            <div className="sd-settings-item-lead">Profil</div>
            <div className="sd-settings-item-value">{accessCode}</div>
          </div>
          {editingProfile ? (
            <div style={{ marginTop: 8, padding: 10, borderRadius: 8, background: 'var(--surface-elevated)', display: 'flex', gap: 6, alignItems: 'center' }}>
              <input
                className="sd-input"
                value={profileName}
                onChange={e => setProfileName(e.target.value)}
                placeholder="Profil ismi"
                style={{ flex: 1, fontSize: 13, padding: '6px 8px' }}
                autoFocus
              />
              <button className="sd-btn sd-btn-primary" onClick={handleSaveProfile} disabled={profileSaving} style={{ padding: '6px 10px', fontSize: 12, minHeight: 32 }}>
                {profileSaving ? 'Kaydediliyor…' : 'Kaydet'}
              </button>
              <button className="sd-btn sd-btn-ghost" onClick={() => { setEditingProfile(false); setProfileName('') }} style={{ padding: '6px 10px', fontSize: 12, minHeight: 32 }}>
                İptal
              </button>
            </div>
          ) : (
            <div className="sd-settings-item" onClick={() => { setProfileName(''); setEditingProfile(true) }} style={{ cursor: 'pointer' }}>
              <div className="sd-settings-item-lead">Hesap</div>
              <div className="sd-settings-item-value">Profili düzenle</div>
            </div>
          )}
          <div className="sd-settings-item" style={{ cursor: 'pointer' }} onClick={() => { const next = theme === 'dark' ? 'light' : 'dark'; localStorage.setItem('ales_theme', next); setTheme(next) }}>
            <div className="sd-settings-item-lead">Görünüm</div>
            <div className="sd-settings-item-value">{theme === 'dark' ? 'Koyu tema' : 'Açık tema'}</div>
          </div>
          <div className="sd-settings-item" style={{ cursor: 'default' }}>
            <div className="sd-settings-item-lead">Model</div>
            <div className="sd-settings-item-value">{selectedModel ? selectedModel.name : 'Seçilmedi — model listeden seçin'}</div>
          </div>
        </div>

        {/* Kişilik / sistem isteği (tek dosya: system_prompts.json) */}
        <div className="sd-settings-section">
          <div className="sd-settings-section-title">Kişilik ve sistem isteği</div>
          <div style={{ marginTop: 8, fontSize: 13, color: 'var(--text-muted)' }}>
            ALES’in her sohbetteki başlangıç sessi ve kıvrımı. Boş bırakılırsa varsayılan kullanılır.
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 10 }}>
            <input id="ales-persona-enabled" type="checkbox" checked={personaEnabled}
              onChange={e => setPersonaEnabled(e.target.checked)} />
            <label htmlFor="ales-persona-enabled" style={{ cursor: 'pointer', margin: 0 }}>Özel sistem isteğini etkinleştir</label>
          </div>
          <textarea
            className="sd-input"
            placeholder="Sistem isteği (ALES’in kime davranacağını söyler)…"
            value={personaText}
            onChange={e => setPersonaText(e.target.value)}
            rows={4}
            style={{ marginTop: 8, minHeight: 90, fontSize: 13 }}
            disabled={personaSaving}
          />
          <div style={{ marginTop: 6, fontSize: 11, color: 'var(--text-muted)' }}>
            {personaChars} karakter
          </div>
          <button className="sd-btn sd-btn-primary" onClick={handlePersonaSave} disabled={personaSaving}
            style={{ marginTop: 10, padding: '10px 20px', width: '100%' }}>
            {personaSaving ? 'Kaydediliyor…' : 'Sistem isteğini kaydet'}
          </button>
        </div>

        {/* Connection test section */}
        <div className="sd-settings-section">
          <div className="sd-settings-section-title">Bağlantı Testi</div>
          <button className="sd-btn sd-btn-primary" onClick={runConnectionTest}
            disabled={testing} style={{ marginTop: 8, padding: '10px 20px', width: '100%' }}>
            {testing ? (<span style={{ display: 'flex', alignItems: 'center', gap: 6, justifyContent: 'center' }}><span className="sd-spinner" style={{ width: 14, height: 14, borderWidth: 2 }}></span> Test ediliyor…</span>) : 'Bağlantı testi'}
          </button>
          {testResults.map((r, i) => (
            <div key={i} className="sd-settings-item" style={{ marginTop: 8, padding: 10, borderRadius: 8,
              background: r.ok ? 'var(--surface)' : 'var(--surface-elevated)',
              borderLeft: r.ok ? '3px solid var(--accent)' : '3px solid var(--red)' }}>
              <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 2 }}>
                {r.provider} — {r.model}
              </div>
              <div style={{ fontSize: 12, color: r.ok ? 'var(--accent)' : 'var(--red)' }}>
                {r.ok ? '✓ OK' : `✗ ${r.status ? r.status + ' ' : ''}${r.error || 'hata'}`}
              </div>
            </div>
          ))}
          {testResults.length === 0 && !testing && (
            <div style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 8 }}>
              Hiçbir API anahtarı tanımlanmamış. Ayarlar'dan en az birini ekleyin.
            </div>
          )}
        </div>

        {/* Models section: refresh + list */}
        <div className="sd-settings-section">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6 }}>
            <div className="sd-settings-section-title">Modeller (groq · gemini · nvidia)</div>
            <button className="sd-btn sd-btn-ghost" onClick={onRefreshModels} disabled={testing} style={{ padding: '6px 10px', fontSize: 11, minHeight: 32 }}>
              Yenile
            </button>
          </div>
          {models.length === 0 ? (
            <div style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 6 }}>
              Model listesi boş. Bağlantı testi yapın veya "Yenile"ye basın.
            </div>
          ) : (
            models.map(m => (
              <div key={m.name} className="sd-settings-item" style={{ marginTop: 6, padding: 8, cursor: 'pointer' }}>
                <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 2 }}>
                  {m.name}
                </div>
                <div style={{ fontSize: 12, color: 'var(--text-soft)' }}>
                  {m.provider} · {m.context_window ? m.context_window + ' ctx' : ''} ·
                  {m.is_working ? 'Çalışıyor' : 'Beklemede'}
                </div>
              </div>
            ))
          )}
        </div>

        <div className="sd-settings-section">
          <div className="sd-settings-item" style={{ cursor: 'pointer' }} onClick={() => setShowAdvanced(!showAdvanced)}>
            <div className="sd-settings-item-lead">Gelişmiş</div>
            <div className="sd-settings-item-value">{showAdvanced ? 'Gizle' : 'API anahtarları'}</div>
          </div>
        </div>

        {/* API keys section (toggleable) */}
        {showAdvanced && (
          <div className="sd-settings-section sd-settings-advanced" style={{ marginTop: 0 }}>
            <div className="sd-settings-section-title">API Anahtarları</div>
            {providers.map(p => (
              <div key={p.id} className="sd-settings-provider">
                <div className="sd-settings-provider-name">{p.name}</div>
                <div style={{ display: 'flex', gap: 6, alignItems: 'center', flex: 1 }}>
                  <input
                    type={showKey[p.key] ? 'text' : 'password'}
                    className="sd-input"
                    placeholder={p.placeholder}
                    value={keys[p.key] || ''}
                    onChange={e => setKeys(prev => ({ ...prev, [p.key]: e.target.value }))}
                  />
                  <button type="button" className="sd-btn sd-btn-ghost"
                    onClick={() => setShowKey(prev => ({ ...prev, [p.key]: !prev[p.key] }))}
                    style={{ padding: '4px 8px', fontSize: 10 }}>
                    {showKey[p.key] ? <Icon name="eyeoff" size={14} /> : <Icon name="eye" size={14} />}
                  </button>
                </div>
              </div>
            ))}
            <button className="sd-btn sd-btn-primary" onClick={handleSave} disabled={saving} style={{ marginTop: 14, padding: '10px 20px' }}>
              {saving ? 'Kaydediliyor…' : 'Kaydet'}
            </button>
          </div>
        )}

        <div className="sd-settings-spacer" />
        <div className="sd-settings-section">
          <div className="sd-settings-item" style={{ cursor: 'pointer', color: 'var(--red)' }} onClick={handleDeleteProfile}>
            <div className="sd-settings-item-lead" style={{ color: 'var(--red)' }}>Hesabı Sil</div>
            <div className="sd-settings-item-value" style={{ color: 'var(--red)' }}>Profil ve anahtarları sil</div>
          </div>
        </div>
        <button className="sd-btn sd-btn-danger" style={{ width: '100%', marginBottom: 12 }} onClick={() => {
          localStorage.removeItem(ACCESS_CODE_KEY)
          window.location.reload()
        }}>
          <Icon name="signout" size={16} style={{ marginRight: 8 }} />
          Çıkış
        </button>
      </div>
      {toast && <Toast open message={toast.message} type={toast.type} onClose={() => setToast(null)} />}
    </div>
  )
}

// ─── HAFIZA MODAL (TASARIM.MD #3): listele, düzenle, sil, hepsini sil, bunu unutma
function MemoryModal({ onClose }) {
  const [items, setItems] = useState([])
  const [text, setText] = useState('')
  const [editingId, setEditingId] = useState(null)
  const [editText, setEditText] = useState('')
  const [saving, setSaving] = useState(false)
  const [toast, setToast] = useState(null)

  useEffect(() => {
    let ignored = false
    authFetch(`${API_URL}/api/memory`)
      .then(async r => {
        const d = await r.json()
        if (!ignored) {
          if (r.ok && Array.isArray(d.items)) setItems(d.items)
          else setToast({ message: d.error || 'Hafıza yüklenemedi.', type: 'error' })
        }
      })
      .catch(() => setToast({ message: 'Sunucuya bağlanılamadı.', type: 'error' }))
    return () => { ignored = true }
  }, [])

  const addItem = async (e) => {
    e.preventDefault()
    const t = text.trim()
    if (!t) return
    setSaving(true)
    try {
      const r = await authFetch(`${API_URL}/api/memory`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: t }),
      })
      const d = await r.json()
      if (r.ok && d.success) {
        setItems([d.item, ...items])
        setText('')
      } else {
        setToast({ message: d.error || 'Eklenemedi.', type: 'error' })
      }
    } catch { setToast({ message: 'Sunucuya bağlanılamadı.', type: 'error' }) }
    finally { setSaving(false) }
  }

  const saveEdit = async (id) => {
    const t = editText.trim()
    if (!t) return
    setSaving(true)
    try {
      const r = await authFetch(`${API_URL}/api/memory/${encodeURIComponent(id)}`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: t }),
      })
      const d = await r.json()
      if (r.ok && d.success) {
        setItems(items.map(i => (i.id === id ? d.item : i)))
        setEditingId(null)
      } else {
        setToast({ message: d.error || 'Kaydedilemedi.', type: 'error' })
      }
    } catch { setToast({ message: 'Sunucuya bağlanılamadı.', type: 'error' }) }
    finally { setSaving(false) }
  }

  const delItem = async (id) => {
    if (!window.confirm('Bu hatırlatma silinsin mi?')) return
    setSaving(true)
    try {
      const r = await authFetch(`${API_URL}/api/memory/${encodeURIComponent(id)}`, { method: 'DELETE' })
      const d = await r.json()
      if (r.ok && d.success) setItems(items.filter(i => i.id !== id))
      else setToast({ message: d.error || 'Silinemedi.', type: 'error' })
    } catch { setToast({ message: 'Sunucuya bağlanılamadı.', type: 'error' }) }
    finally { setSaving(false) }
  }

  const clearAll = async () => {
    if (!window.confirm('Tüm hafıza silinsin mi? Geri alınamaz.')) return
    setSaving(true)
    try {
      const r = await authFetch(`${API_URL}/api/memory/all`, { method: 'DELETE' })
      const d = await r.json()
      if (r.ok && d.success) setItems([])
      else setToast({ message: d.error || 'Temizlenemedi.', type: 'error' })
    } catch { setToast({ message: 'Sunucuya bağlanılamadı.', type: 'error' }) }
    finally { setSaving(false) }
  }

  return (
    <div className="sd-settings-screen">
      <div className="sd-settings-header">
        <button className="sd-btn sd-btn-ghost" onClick={onClose} style={{ padding: '6px 10px' }} aria-label="Kapat">
          <Icon name="close" size={18} />
        </button>
        <div className="sd-settings-title">Hafıza</div>
        <div className="sd-settings-spacer" />
      </div>
      {toast && <Toast open message={toast.message} type={toast.type} onClose={() => setToast(null)} />}
      <div className="sd-settings-list">
        <div className="sd-settings-section">
          <div className="sd-settings-section-title">Hatırlatmalar</div>
          {items.length === 0 ? (
            <div className="sd-settings-item" style={{ cursor: 'default', background: 'transparent', border: 'none', color: 'var(--text-dim)' }}>
              Henüz hatırlatma yok. Aşağıdan "Bunu unutma" ekleyebilirsin.
            </div>
          ) : (
            items.map(item => {
              const editing = editingId === item.id
              return (
                <div key={item.id} className="sd-settings-item" style={{ gap: 8, alignItems: 'center' }}>
                  {editing ? (
                    <>
                      <input className="sd-input" autoFocus value={editText} onChange={e => setEditText(e.target.value)} />
                      <button className="sd-btn sd-btn-primary" style={{ minHeight: 36, padding: '0 12px', fontSize: 'var(--text-xs)' }} onClick={() => saveEdit(item.id)}>Kaydet</button>
                      <button className="sd-btn sd-btn-ghost" style={{ minHeight: 36, padding: '0 10px', fontSize: 'var(--text-xs)' }} onClick={() => setEditingId(null)}>İptal</button>
                    </>
                  ) : (
                    <>
                      <span className="sd-settings-item-lead" title={item.text || ''}>{item.text || ''}</span>
                      <div className="sd-settings-spacer" />
                      <span className="sd-settings-item-value">{item.time || ''}</span>
                      <button className="sd-btn sd-btn-ghost" style={{ minHeight: 36, padding: '0 8px', fontSize: 'var(--text-xs)' }} onClick={() => { setEditingId(item.id); setEditText(item.text || '') }}>Düzenle</button>
                      <button className="sd-btn sd-btn-danger" style={{ minHeight: 36, padding: '0 10px', fontSize: 'var(--text-xs)' }} onClick={() => delItem(item.id)}>Sil</button>
                    </>
                  )}
                </div>
              )
            })
          )}
        </div>
        <div className="sd-settings-section">
          <div className="sd-settings-section-title">Yeni hatırlatma</div>
          <form onSubmit={addItem} style={{ display: 'flex', gap: 8, marginTop: 6 }}>
            <input className="sd-input" placeholder="Örn. anahtarımı evde sola koydum" value={text} onChange={e => setText(e.target.value)} />
            <button className="sd-btn sd-btn-primary" disabled={saving || !text.trim()} style={{ minHeight: 44 }}>{saving ? 'Ekleniyor…' : 'Bunu unutma'}</button>
          </form>
          <button className="sd-btn sd-btn-danger" style={{ width: '100%', marginTop: 8 }} disabled={saving || items.length === 0} onClick={clearAll}>Tümünü sil</button>
        </div>
      </div>
    </div>
  )
}

// ─── PROJELER MODAL (TASARIM.MD #6): liste, secim, ekle, sil
function ProjectsModal({ onClose }) {
  const [projects, setProjects] = useState([])
  const [active, setActive] = useState(null)
  const [name, setName] = useState('')
  const [cwd, setCwd] = useState('')
  const [saving, setSaving] = useState(false)
  const [toast, setToast] = useState(null)

  useEffect(() => {
    let ignored = false
    authFetch(`${API_URL}/api/projects`)
      .then(async r => {
        const d = await r.json()
        if (!ignored && r.ok && d.success) {
          setProjects(d.projects || [])
          setActive(d.active || null)
        }
      })
      .catch(() => {})
    return () => { ignored = true }
  }, [])

  const addProject = async (e) => {
    e.preventDefault()
    const n = name.trim()
    if (!n) return
    setSaving(true)
    try {
      const r = await authFetch(`${API_URL}/api/projects`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: n, cwd: cwd.trim() }),
      })
      const d = await r.json()
      if (r.ok && d.success) {
        setProjects([d.project, ...projects])
        setName('')
        setCwd('')
      } else {
        setToast({ message: d.error || 'Eklenemedi.', type: 'error' })
      }
    } catch { setToast({ message: 'Sunucuya bağlanılamadı.', type: 'error' }) }
    finally { setSaving(false) }
  }

  const selectProject = async (id) => {
    setSaving(true)
    try {
      const r = await authFetch(`${API_URL}/api/projects/active`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project_id: id }),
      })
      const d = await r.json()
      if (r.ok && d.success) {
        setActive(d.active)
        setToast({ message: 'Proje seçildi: ' + (d.cwd || '(bu klasör)'), type: 'success' })
      } else {
        setToast({ message: d.error || 'Seçilemedi.', type: 'error' })
      }
    } catch { setToast({ message: 'Sunucuya bağlanılamadı.', type: 'error' }) }
    finally { setSaving(false) }
  }

  const deleteProject = async (id) => {
    if (!window.confirm('Bu proje listeden çıkarılsın mı?')) return
    setSaving(true)
    try {
      const r = await authFetch(`${API_URL}/api/projects/${encodeURIComponent(id)}`, { method: 'DELETE' })
      const d = await r.json()
      if (r.ok && d.success) {
        setProjects(projects.filter(p => p.id !== id))
        if (active === id) setActive(null)
      } else {
        setToast({ message: d.error || 'Silinemedi.', type: 'error' })
      }
    } catch { setToast({ message: 'Sunucuya bağlanılamadı.', type: 'error' }) }
    finally { setSaving(false) }
  }

  return (
    <div className="sd-settings-screen">
      <div className="sd-settings-header">
        <button className="sd-btn sd-btn-ghost" onClick={onClose} style={{ padding: '6px 10px' }} aria-label="Kapat">
          <Icon name="close" size={18} />
        </button>
        <div className="sd-settings-title">Projeler</div>
        <div className="sd-settings-spacer" />
      </div>
      {toast && <Toast open message={toast.message} type={toast.type} onClose={() => setToast(null)} />}
      <div className="sd-settings-list">
        <div className="sd-settings-section">
          <div className="sd-settings-section-title">Kayitli projeler</div>
          {projects.length === 0 ? (
            <div className="sd-settings-item" style={{ cursor: 'default', background: 'transparent', border: 'none', color: 'var(--text-dim)' }}>
              Henüz proje yok. Aşağıdan ekleyebilirsin.
            </div>
          ) : (
            projects.map(p => (
              <div key={p.id} className="sd-settings-item" style={{ gap: 8, alignItems: 'center' }}>
                <span className="sd-settings-item-lead" title={p.name}>{p.name}</span>
                <div className="sd-settings-spacer" />
                <span className="sd-settings-item-value" title={p.cwd || ''}>{p.cwd || '(bu klasör)'}</span>
                <button className="sd-btn sd-btn-ghost" disabled={active === p.id} style={{ minHeight: 36, padding: '0 8px', fontSize: 'var(--text-xs)' }} onClick={() => selectProject(p.id)}>
                  {active === p.id ? 'Seçili' : 'Seç'}
                </button>
                <button className="sd-btn sd-btn-danger" style={{ minHeight: 36, padding: '0 10px', fontSize: 'var(--text-xs)' }} onClick={() => deleteProject(p.id)}>Sil</button>
              </div>
            ))
          )}
        </div>
        <div className="sd-settings-section">
          <div className="sd-settings-section-title">Yeni proje</div>
          <form onSubmit={addProject} style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 6 }}>
            <input className="sd-input" placeholder="Proje adi (örn. web sitesi)" value={name} onChange={e => setName(e.target.value)} />
            <input className="sd-input" placeholder="Klasor yolu (bos birakilabilir)" value={cwd} onChange={e => setCwd(e.target.value)} />
            <button className="sd-btn sd-btn-primary" disabled={saving || !name.trim()} style={{ minHeight: 44 }}>{saving ? 'Ekleniyor…' : 'Proje ekle'}</button>
          </form>
          <div className="sd-settings-item-value" style={{ color: 'var(--text-dim)' }}>
            Secilen projenin klasoru sohbetin calisma dizini olur (CLAUDE.md ve hafiza o klasora baglidir).
          </div>
        </div>
      </div>
    </div>
  )
}

// ─── YAPILACAKLAR MODAL (TASARIM.MD #6): ekle, tamamla/isaretle, sil
function TodosModal({ onClose }) {
  const [todos, setTodos] = useState([])
  const [text, setText] = useState('')
  const [saving, setSaving] = useState(false)
  const [toast, setToast] = useState(null)

  useEffect(() => {
    let ignored = false
    authFetch(`${API_URL}/api/todos`)
      .then(async r => {
        const d = await r.json()
        if (!ignored && r.ok && Array.isArray(d.todos)) setTodos(d.todos)
      })
      .catch(() => {})
    return () => { ignored = true }
  }, [])

  const save = async (next) => {
    setTodos(next)
    setSaving(true)
    try {
      const r = await authFetch(`${API_URL}/api/todos`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ todos: next }),
      })
      const d = await r.json()
      if (!r.ok || !d.success) {
        setToast({ message: d.error || 'Kaydedilemedi.', type: 'error' })
      }
    } catch { setToast({ message: 'Sunucuya bağlanılamadı.', type: 'error' }) }
    finally { setSaving(false) }
  }

  const addTodo = (e) => {
    e.preventDefault()
    const t = text.trim()
    if (!t) return
    const item = { id: String(Date.now()), text: t, status: 'pending' }
    save([item, ...todos])
    setText('')
  }

  const toggleTodo = (id) => {
    save(todos.map(t => (t.id === id ? { ...t, status: t.status === 'done' ? 'pending' : 'done' } : t)))
  }

  const deleteTodo = (id) => {
    save(todos.filter(t => t.id !== id))
  }

  return (
    <div className="sd-settings-screen">
      <div className="sd-settings-header">
        <button className="sd-btn sd-btn-ghost" onClick={onClose} style={{ padding: '6px 10px' }} aria-label="Kapat">
          <Icon name="close" size={18} />
        </button>
        <div className="sd-settings-title">Görevler</div>
        <div className="sd-settings-spacer" />
      </div>
      {toast && <Toast open message={toast.message} type={toast.type} onClose={() => setToast(null)} />}
      <div className="sd-settings-list">
        <div className="sd-settings-section">
          <div className="sd-settings-section-title">Yapilacaklar</div>
          {todos.length === 0 ? (
            <div className="sd-settings-item" style={{ cursor: 'default', background: 'transparent', border: 'none', color: 'var(--text-dim)' }}>
              Henüz görev yok. Aşağıdan ekleyebilirsin.
            </div>
          ) : (
            todos.map(t => (
              <div key={t.id} className="sd-settings-item" style={{ gap: 8, alignItems: 'center' }}>
                <input type="checkbox" checked={t.status === 'done'} style={{ accentColor: 'var(--accent)' }} onChange={() => toggleTodo(t.id)} />
                <span style={{ textDecoration: t.status === 'done' ? 'line-through' : 'none', color: t.status === 'done' ? 'var(--text-dim)' : 'var(--text)' }}>{t.text}</span>
                <div className="sd-settings-spacer" />
                <span className="sd-settings-item-value">{t.status === 'done' ? 'Tamamlandi' : t.status === 'in_progress' ? 'Devam ediyor' : 'Bekliyor'}</span>
                <button className="sd-btn sd-btn-danger" style={{ minHeight: 36, padding: '0 10px', fontSize: 'var(--text-xs)' }} onClick={() => deleteTodo(t.id)}>Sil</button>
              </div>
            ))
          )}
        </div>
        <div className="sd-settings-section">
          <div className="sd-settings-section-title">Yeni görev</div>
          <form onSubmit={addTodo} style={{ display: 'flex', gap: 8, marginTop: 6 }}>
            <input className="sd-input" placeholder="Ornek: raporu bitir" value={text} onChange={e => setText(e.target.value)} />
            <button className="sd-btn sd-btn-primary" disabled={saving || !text.trim()} style={{ minHeight: 44 }}>{saving ? 'Ekleniyor…' : 'Ekle'}</button>
          </form>
        </div>
      </div>
    </div>
  )
}

function SchedulesModal({ onClose }) {
  const [schedules, setSchedules] = useState([])
  const [time, setTime] = useState('')
  const [message, setMessage] = useState('')
  const [saving, setSaving] = useState(false)
  const [toast, setToast] = useState(null)

  const load = () => {
    let ignored = false
    authFetch(`${API_URL}/api/schedules`)
      .then(async r => {
        if (!ignored && r.ok) { const d = await r.json(); if (Array.isArray(d.schedules)) setSchedules(d.schedules) }
      })
      .catch(() => {})
    return () => { ignored = true }
  }
  useEffect(() => { load() }, [])

  const addSchedule = (e) => {
    e.preventDefault()
    const t = time.trim(), m = message.trim()
    if (!t || !m) return
    setSaving(true)
    authFetch(`${API_URL}/api/schedules`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ time: t, message: m }),
    })
      .then(async r => {
        const d = await r.json()
        if (!r.ok || !d.success) setToast({ message: d.error || 'Eklenemedi.', type: 'error' })
        else { setSchedules([d.schedule, ...schedules]); setTime(''); setMessage('') }
      })
      .catch(() => setToast({ message: 'Sunucuya bağlanılamadı.', type: 'error' }))
      .finally(() => setSaving(false))
  }

  const deleteSchedule = (id) => {
    setSaving(true)
    authFetch(`${API_URL}/api/schedules/${id}`, { method: 'DELETE' })
      .then(async r => {
        const d = await r.json()
        if (!r.ok || !d.success) setToast({ message: d.error || 'Silinemedi.', type: 'error' })
      })
      .catch(() => setToast({ message: 'Sunucuya bağlanılamadı.', type: 'error' }))
      .finally(() => { setSaving(false); load() })
  }

  return (
    <div className="sd-settings-screen">
      <div className="sd-settings-header">
        <button className="sd-btn sd-btn-ghost" onClick={onClose} style={{ padding: '6px 10px' }} aria-label="Kapat">
          <Icon name="close" size={18} />
        </button>
        <div className="sd-settings-title">Zamanlama</div>
        <div className="sd-settings-spacer" />
      </div>
      {toast && <Toast open message={toast.message} type={toast.type} onClose={() => setToast(null)} />}
      <div className="sd-settings-list">
        <div className="sd-settings-section">
          <div className="sd-settings-section-title">Zamanli gorevler (gunluk HH:MM)</div>
          {schedules.length === 0 ? (
            <div className="sd-settings-item" style={{ cursor: 'default', background: 'transparent', border: 'none', color: 'var(--text-dim)' }}>
              Zamanli gorev yok. Aşağıdan ekleyebilirsin.
            </div>
          ) : (
            schedules.map(s => (
              <div key={s.id} className="sd-settings-item" style={{ gap: 8, alignItems: 'center' }}>
                <span style={{ fontWeight: 600, minWidth: 50 }}>{s.time}</span>
                <span style={{ flex: 1, minWidth: 0 }}>{s.message}</span>
                <div className="sd-settings-spacer" />
                <span className="sd-settings-item-value" style={{ fontSize: 'var(--text-xs)', color: 'var(--text-dim)' }}>{s.created_at || ''}</span>
                <button className="sd-btn sd-btn-danger" style={{ minHeight: 36, padding: '0 10px', fontSize: 'var(--text-xs)' }} onClick={() => deleteSchedule(s.id)}>Sil</button>
              </div>
            ))
          )}
        </div>
        <div className="sd-settings-section">
          <div className="sd-settings-section-title">Yeni zamanli gorev</div>
          <form onSubmit={addSchedule} style={{ display: 'flex', gap: 8, marginTop: 6, flexWrap: 'wrap' }}>
            <input className="sd-input" type="time" value={time} onChange={e => setTime(e.target.value)} />
            <input className="sd-input" placeholder="Ornek: toplantı hatirlatmasi" value={message} onChange={e => setMessage(e.target.value)} />
            <button className="sd-btn sd-btn-primary" disabled={saving || !time || !message} style={{ minHeight: 44 }}>{saving ? 'Ekleniyor…' : 'Ekle'}</button>
          </form>
        </div>
      </div>
    </div>
  )
}

function NotificationsModal({ onClose }) {
  const [notifications, setNotifications] = useState([])
  const [saving, setSaving] = useState(false)
  const [toast, setToast] = useState(null)

  const load = () => {
    let ignored = false
    authFetch(`${API_URL}/api/notifications`)
      .then(async r => {
        if (!ignored && r.ok) { const d = await r.json(); if (Array.isArray(d.notifications)) setNotifications(d.notifications) }
      })
      .catch(() => {})
    return () => { ignored = true }
  }
  useEffect(() => { load() }, [])

  const deleteNotification = (id) => {
    setSaving(true)
    authFetch(`${API_URL}/api/notifications/${id}`, { method: 'DELETE' })
      .then(async r => {
        const d = await r.json()
        if (!r.ok || !d.success) setToast({ message: d.error || 'Silinemedi.', type: 'error' })
      })
      .catch(() => setToast({ message: 'Sunucuya bağlanılamadı.', type: 'error' }))
      .finally(() => { setSaving(false); load() })
  }

  return (
    <div className="sd-settings-screen">
      <div className="sd-settings-header">
        <button className="sd-btn sd-btn-ghost" onClick={onClose} style={{ padding: '6px 10px' }} aria-label="Kapat">
          <Icon name="close" size={18} />
        </button>
        <div className="sd-settings-title">Bildirimler</div>
        <div className="sd-settings-spacer" />
      </div>
      {toast && <Toast open message={toast.message} type={toast.type} onClose={() => setToast(null)} />}
      <div className="sd-settings-list">
        <div className="sd-settings-section">
          <div className="sd-settings-section-title">Bildirimler (eskiden yeniye)</div>
          {notifications.length === 0 ? (
            <div className="sd-settings-item" style={{ cursor: 'default', background: 'transparent', border: 'none', color: 'var(--text-dim)' }}>
              Bildirim yok.
            </div>
          ) : (
            notifications.map(n => (
              <div key={n.id} className="sd-settings-item" style={{ gap: 8, alignItems: 'center' }}>
                <span style={{ fontWeight: 600 }}>{n.title || 'Hatirlatma'}</span>
                <span style={{ flex: 1, minWidth: 0 }}>{n.message || ''}</span>
                <div className="sd-settings-spacer" />
                <span className="sd-settings-item-value" style={{ fontSize: 'var(--text-xs)', color: 'var(--text-dim)' }}>{n.time || ''}</span>
                <button className="sd-btn sd-btn-danger" style={{ minHeight: 36, padding: '0 10px', fontSize: 'var(--text-xs)' }} onClick={() => deleteNotification(n.id)}>Sil</button>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  )
}

// ─── SITE TURU / GEZINTI MODALI (walkthrough) ────────────────
const TOUR_STEPS = [
  { icon: 'chat', title: 'Sohbet', desc: 'ALES ile mesajlaşın, görsel ekleyin veya sesli girin. Yanıtlar bellek destekli gelir.' },
  { icon: 'list', title: 'Hafıza', desc: "Drawer'dan 'Hafıza'ya girerek ALES'in hatırladıklarını görebilir, düzenleyip silebilirsiniz." },
  { icon: 'file', title: 'Projeler', desc: 'Çalışma klasörlerinizi proje olarak kaydedin ve sohbetlerinizi ona bağlayın.' },
  { icon: 'check', title: 'Görevler', desc: 'Yapılacakları ekleyin, tamamlandı olarak işaretleyip takip edin.' },
  { icon: 'history', title: 'Zamanlama', desc: 'Günlük belirli saatlerde hatırlatmalar kurun.' },
  { icon: 'star', title: 'Bildirimler', desc: 'Sistem bildirimlerini ve uyarıları görüntüleyin.' },
  { icon: 'settings', title: 'Ayarlar', desc: 'API anahtarları, kişilik (sistem isteği), tema ve bağlantı testi.' },
]

function TourModal({ onClose }) {
  const [step, setStep] = useState(null) // null = hoş geldin ekranı

  const welcome = (
    <>
      <div className="sd-tour-step-icon"><Icon name="compass" size={28} /></div>
      <div className="sd-tour-step-title">Hoş geldin, ALES</div>
      <div className="sd-tour-step-desc">Sohbet, hafıza, projeler ve daha fazlasını adım adım keşfedin.</div>
    </>
  )

  const current = step === null ? welcome : TOUR_STEPS[step]
  const isLast = step === TOUR_STEPS.length - 1

  return (
    <div className="sd-tour-overlay" onClick={onClose}>
      <div className="sd-tour-modal" onClick={e => e.stopPropagation()}>
        <div className="sd-tour-header">
          <div className="sd-tour-brand">
            <div className="sd-brand-mark">A</div>
            <div className="sd-tour-title">ALES Gezinti</div>
          </div>
          <button className="sd-btn sd-btn-ghost" onClick={onClose} style={{ padding: '6px 10px' }} aria-label="Kapat">
            <Icon name="close" size={18} />
          </button>
        </div>
        <div className="sd-tour-body">
          {step === null && (
            <div style={{ fontSize: 'var(--text-xs)', color: 'var(--text-dim)' }}>
              Site turuna başlamak için aşağıdaki "Başla" düğmesine basın.
            </div>
          )}
          <div className="sd-tour-step">
            <div className="sd-tour-step-icon"><Icon name={current.icon} size={26} /></div>
            <div className="sd-tour-step-title">{current.title}</div>
            <div className="sd-tour-step-desc">{current.desc}</div>
          </div>
          {step !== null && <div className="sd-tour-progress">Adım {step + 1} / {TOUR_STEPS.length}</div>}
        </div>
        <div className="sd-tour-nav">
          {step === null ? (
            <button className="sd-btn sd-btn-ghost" onClick={onClose}>Kapat</button>
          ) : (
            <button className="sd-btn sd-btn-ghost" disabled={step === 0} onClick={() => setStep(step - 1)}>
              Geri
            </button>
          )}
          <button className="sd-btn sd-btn-ghost" onClick={onClose}>Kapat</button>
          {step === null ? (
            <button className="sd-btn sd-btn-primary" onClick={() => setStep(0)}>Başla</button>
          ) : isLast ? (
            <button className="sd-btn sd-btn-primary" onClick={onClose}>Tamamla</button>
          ) : (
            <button className="sd-btn sd-btn-primary" onClick={() => setStep(step + 1)}>İleri</button>
          )}
        </div>
      </div>
    </div>
  )
}

// ─── FEATURE EXPLORER (ALES'i farkli kılan ozellikler) ────────────────
function FeatureExplorer({ onClose, features }) {
  return (
    <div className="sd-settings-screen">
      <div className="sd-settings-header">
        <button className="sd-btn sd-btn-ghost" onClick={onClose} style={{ padding: '6px 10px' }} aria-label="Kapat">
          <Icon name="close" size={18} />
        </button>
        <div className="sd-settings-title">ALES Özellikleri</div>
        <div className="sd-settings-spacer" />
      </div>
      <div className="sd-settings-list">
        <div className="sd-settings-section">
          <div className="sd-settings-section-title">ALES'i Farkli Kılan Şeyler</div>
          <div style={{ marginTop: 8, fontSize: 13, color: 'var(--text-soft)' }}>
            Diger AI sohbet uygulamalarindan ayiran benzersiz ozellikler.
          </div>
          {features.length > 0 ? (
            features.map((f, i) => (
              <div key={i} className="sd-settings-item" style={{ marginTop: 10, padding: 12, borderRadius: 10, background: 'var(--surface-elevated)', border: '1px solid var(--line)' }}>
                <div style={{ display: 'flex', alignItems: 'flex-start', gap: 10 }}>
                  <div style={{ fontSize: 16, marginTop: 2 }}>🔹</div>
                  <div style={{ flex: 1 }}>
                    <div style={{ fontWeight: 600, fontSize: 14, marginBottom: 4 }}>{f.title}</div>
                    <div style={{ fontSize: 13, color: 'var(--text-soft)', lineHeight: 1.5 }}>{f.desc}</div>
                  </div>
                </div>
              </div>
            ))
          ) : (
            <div style={{ fontSize: 12, color: 'var(--text-dim)', marginTop: 10 }}>
              Özellik listesi yüklenemedi. Yeniden deneyin.
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

// ─── MAIN APP ────────────────────────────────────────────────────
export default function App() {
  const [authChecking, setAuthChecking] = useState(true)
  const [authUser, setAuthUser] = useState(null)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [showSettings, setShowSettings] = useState(false)
  const [input, setInput] = useState('')
  const [connected, setConnected] = useState(false)
  const [thinking, setThinking] = useState(false)
  const [lastError, setLastError] = useState(null)
  const [effort, setEffort] = useState('orta')
  const [models, setModels] = useState([])
  const [selectedModel, setSelectedModel] = useState(null)
  const [memoryOpen, setMemoryOpen] = useState(false)
  const [showProjects, setShowProjects] = useState(false)
  const [showTodos, setShowTodos] = useState(false)
  const [showSchedules, setShowSchedules] = useState(false)
  const [showNotifications, setShowNotifications] = useState(false)
  const [attachedImage, setAttachedImage] = useState(null)
  const [attachedPreview, setAttachedPreview] = useState(null)
  const [attachedFiles, setAttachedFiles] = useState([])
  const [toast, setToast] = useState(null)
  const [memoryItems, setMemoryItems] = useState([])
  const [showFeatures, setShowFeatures] = useState(false)
  const [features, setFeatures] = useState([])
  const [tourOpen, setTourOpen] = useState(false)
  const [tourStep, setTourStep] = useState(null) // null = hoş geldin ekranı
  // Permission request pending from backend (bash tool etc.). { tool_call_id, command, reason }
  const [pendingPermission, setPendingPermission] = useState(null)

  const [conversations, setConversations] = useState(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(CONV_STORAGE_KEY) || '[]')
      if (Array.isArray(saved) && saved.length > 0) return saved
    } catch {}
    return [{ id: `conv_${Date.now()}`, title: DEFAULT_CONV_TITLE, messages: [] }]
  })
  const [activeConvId, setActiveConvId] = useState(() => conversations[0]?.id)
  const [autoScroll, setAutoScroll] = useState(true)

  const wsRef = useRef(null)
  const messagesRef = useRef(null)
  const bottomRef = useRef(null)
  const scrollBtnRef = useRef(null)
  const reconnectRef = useRef(null)
  const isMountedRef = useRef(true)
  const isUserScrollingRef = useRef(false)
  const connectingRef = useRef(false)
  const thinkingTimeoutRef = useRef(null)

  const activeConv = conversations.find(c => c.id === activeConvId) || conversations[0]
  const messages = activeConv?.messages || []

  useEffect(() => {
    try { localStorage.setItem(CONV_STORAGE_KEY, JSON.stringify(conversations.slice(0, 30))) } catch {}
  }, [conversations])

  useEffect(() => {
    const savedCode = localStorage.getItem(ACCESS_CODE_KEY)
    if (!savedCode) { setAuthChecking(false); return }
    authFetch(`${API_URL}/api/profile/load`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ access_code: savedCode })
    })
      .then(async r => {
        const d = await r.json()
        if (r.ok && (d.success || d.ok)) setAuthUser({ access_code: savedCode, name: d.name || `Profil_${savedCode}` })
        else localStorage.removeItem(ACCESS_CODE_KEY)
      })
      .catch(() => {})
      .finally(() => setAuthChecking(false))
  }, [])

  // 401 on any API call (e.g. token invalid after redeploy): clear stale
  // credentials and show the login screen so the user can log in again.
  useEffect(() => {
    const onUnauth = () => {
      try {
        localStorage.removeItem('ales_token')
        localStorage.removeItem(ACCESS_CODE_KEY)
      } catch {}
      setAuthUser(null)
      setConnected(false)
    }
    window.addEventListener('ales-unauthorized', onUnauth)
    return () => window.removeEventListener('ales-unauthorized', onUnauth)
  }, [])

  useEffect(() => {
    if (!authUser) return
    let ignored = false
    authFetch(`${API_URL}/api/memory`)
      .then(async r => {
        const d = await r.json()
        if (!ignored && r.ok && Array.isArray(d.items)) setMemoryItems(d.items)
      })
      .catch(() => {})
    fetchModels()
    fetchFeatures()
    return () => { ignored = true }
  }, [authUser])

  // Scroll management: auto-scroll only when user is at bottom AND not manually scrolling
  const scrollToBottom = useCallback(() => {
    if (!autoScroll) return
    const el = messagesRef.current
    if (el) {
      el.scrollTop = el.scrollHeight
    }
  }, [autoScroll])

  const handleScroll = useCallback((e) => {
    const el = e.currentTarget
    const isAtBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 40
    if (isAtBottom) {
      isUserScrollingRef.current = false
      setAutoScroll(true)
    } else {
      isUserScrollingRef.current = true
      setAutoScroll(false)
    }
  }, [])

  useEffect(() => {
    if (messages.length > 0 && autoScroll) {
      scrollToBottom()
    }
  }, [messages.length, thinking, autoScroll, scrollToBottom])

  useEffect(() => {
    if (messages.length > 0 && autoScroll) {
      bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
    }
  }, [messages.length, autoScroll])

  const appendMessage = useCallback((msg) => {
    setConversations(prev => prev.map(c => {
      if (c.id !== activeConvId) return c
      const nextMsgs = [...c.messages, msg]
      const nextTitle = (c.title === DEFAULT_CONV_TITLE && msg.role === 'user')
        ? msg.content.slice(0, 36) + (msg.content.length > 36 ? '…' : '')
        : c.title
      return { ...c, title: nextTitle, messages: nextMsgs }
    }))
  }, [activeConvId])

  const connectWS = useCallback(async () => {
    if (!authUser || !isMountedRef.current || connectingRef.current) return
    if (wsRef.current?.readyState === WebSocket.OPEN) return
    connectingRef.current = true
    let sid = ''
    let loginFailed = false
    try {
      const lr = await authFetch(`${API_URL}/api/auth/login`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ access_code: authUser.access_code })
      })
      if (lr.ok) {
        const ld = await lr.json()
        sid = ld.session_id || ''
        if (ld.token) localStorage.setItem('ales_token', ld.token)
      } else {
        loginFailed = true
      }
    } catch {
      loginFailed = true
    }
    if (loginFailed || !sid) {
      setConnected(false)
      setLastError('Sunucuya bağlanılamadı. Giriş yapılamadı, internet veya sunucu sorunu olabilir.')
      setToast({ message: 'Sunucuya bağlanılamadı (giriş hatası).', type: 'error' })
      connectingRef.current = false
      if (authUser) reconnectRef.current = setTimeout(connectWS, 5000)
      return
    }
    if (!isMountedRef.current) {
      connectingRef.current = false
      return
    }
    const ws = new WebSocket(sid ? `${WS_URL}?session_id=${encodeURIComponent(sid)}` : WS_URL)
    wsRef.current = ws
    ws.onopen = () => {
      connectingRef.current = false
      if (isMountedRef.current) {
        setConnected(true)
        setLastError(null)
      }
    }
    ws.onclose = () => {
      connectingRef.current = false
      if (thinkingTimeoutRef.current) { clearTimeout(thinkingTimeoutRef.current); thinkingTimeoutRef.current = null }
      if (isMountedRef.current && !wsRef.current?.closedByUser) {
        setConnected(false)
        setThinking(false)
        setLastError('Sunucu bağlantısı koptu. Yeniden deneniyor…')
        setToast({ message: 'Sunucu bağlantısı koptu, yeniden deneniyor.', type: 'error' })
        if (authUser) reconnectRef.current = setTimeout(connectWS, 3000)
      }
    }
    ws.onerror = () => {
      connectingRef.current = false
      setConnected(false)
      setLastError('Sunucuya bağlanılamadı. İnternet bağlantınızı ve sunucuyu kontrol edin.')
      setToast({ message: 'Sunucuya bağlanılamadı (internet/sunucu sorunu).', type: 'error' })
      wsRef.current?.close()
    }
    ws.onmessage = (e) => {
      try {
        const data = JSON.parse(e.data)
        switch (data.type) {
          case 'thinking':
            setThinking(true)
            break
          case 'status':
            setThinking(true)
            break
          case 'response':
            if (thinkingTimeoutRef.current) { clearTimeout(thinkingTimeoutRef.current); thinkingTimeoutRef.current = null }
            setThinking(false)
            appendMessage({ role: 'assistant', content: data.content })
            break
          case 'error':
            if (thinkingTimeoutRef.current) { clearTimeout(thinkingTimeoutRef.current); thinkingTimeoutRef.current = null }
            setThinking(false)
            setLastError(data.content || 'Bir hata oluştu.')
            setToast({ message: data.content || 'Bir hata oluştu.', type: 'error' })
            if (data.content && data.content.includes('Authentication')) {
              localStorage.removeItem(ACCESS_CODE_KEY)
              setAuthUser(null)
            }
            break
          case 'thought':
            appendMessage({ role: 'assistant', kind: 'thought', content: data.content || '' })
            break
          case 'tool_call':
            appendMessage({ role: 'assistant', kind: 'tool_call', tool: data.tool, args: data.args })
            break
          case 'tool_result':
            appendMessage({ role: 'assistant', kind: 'tool_result', tool: data.tool, result: data.result })
            break
          case 'tool_denied':
            appendMessage({ role: 'assistant', kind: 'tool_denied', tool: data.tool, reason: data.reason })
            break
          case 'tool_error':
            appendMessage({ role: 'assistant', kind: 'tool_error', tool: data.tool, error: data.error })
            break
          case 'todos':
            break
          case 'permission_request':
            setPendingPermission({ tool_call_id: data.tool_call_id, command: data.command || 'komut', reason: data.reason || '' })
            break
          default:
            break
        }
      } catch (err) {
        console.error('[ALES] ws message parse error:', err)
      }
    }
  }, [authUser, appendMessage])

  useEffect(() => {
    isMountedRef.current = true
    if (authUser) connectWS()
    return () => {
      isMountedRef.current = false
      clearTimeout(reconnectRef.current)
      if (wsRef.current) {
        wsRef.current.closedByUser = true
        wsRef.current.close()
      }
    }
  }, [authUser, connectWS])

  // Escape: drawer ve açık modalları kapat
  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== 'Escape') return
      if (drawerOpen) { setDrawerOpen(false); return }
      if (showSettings) { setShowSettings(false); return }
      if (memoryOpen) { setMemoryOpen(false); return }
      if (showProjects) { setShowProjects(false); return }
      if (showTodos) { setShowTodos(false); return }
      if (showSchedules) { setShowSchedules(false); return }
      if (showNotifications) { setShowNotifications(false); return }
      if (tourOpen) { setTourOpen(false); return }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [drawerOpen, showSettings, memoryOpen, showProjects, showTodos, showSchedules, showNotifications, tourOpen])

  const attachImage = (e) => {
    const file = e.target.files && e.target.files[0]
    if (!file) return
    if (!file.type || !file.type.startsWith('image/')) {
      setToast({ message: 'Sadece gorsel dosyasi secin.', type: 'error' }); return
    }
    if (file.size > 2 * 1024 * 1024) {
      setToast({ message: 'Gorsel en fazla 2 MB olabilir.', type: 'error' }); return
    }
    setAttachedImage(file)
    setAttachedPreview(URL.createObjectURL(file))
    e.target.value = ''
  }

  const removeAttachment = () => {
    setAttachedImage(null)
    if (attachedPreview) URL.revokeObjectURL(attachedPreview)
    setAttachedPreview(null)
  }

  const fmtSize = (bytes) => {
    if (!bytes) return '0 B'
    const k = 1024
    const sizes = ['B', 'KB', 'MB', 'GB']
    const i = Math.floor(Math.log(bytes) / Math.log(k))
    return parseFloat((bytes / Math.pow(k, i)).toFixed(i ? 1 : 0)) + ' ' + sizes[i]
  }

  const attachFile = (e) => {
    const file = e.target.files && e.target.files[0]
    if (!file) return
    setAttachedFiles(prev => [...prev, { name: file.name, size: file.size, type: file.type }])
    e.target.value = ''
  }

  const removeFile = (name) => {
    setAttachedFiles(prev => prev.filter(f => f.name !== name))
  }

  const startVoice = () => {
    const Ctor = typeof window !== 'undefined' && (window.webkitSpeechRecognition || window.SpeechRecognition)
    if (!Ctor) {
      setToast({ message: 'Bu tarayici sesli girisi (konusmadan yazma) desteklemiyor.', type: 'error' }); return
    }
    const rec = new Ctor()
    rec.lang = 'tr-TR'
    rec.interimResults = false
    rec.onresult = (e) => {
      const t = e.results[0][0].transcript
      setInput(t || input)
    }
    rec.onerror = () => { setToast({ message: 'Ses anlasimadi, tekrar deneyin.', type: 'error' }) }
    rec.start()
  }

  const toDataUrl = (file) => new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result)
    reader.onerror = reject
    reader.readAsDataURL(file)
  })

  const sendMessage = async (overrideText) => {
    const text = (typeof overrideText === 'string' ? overrideText : input).trim()
    if (!text && !attachedImage && attachedFiles.length === 0) return
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) {
      setToast({ message: 'Sunucuya bağlı değil, mesaj gönderilemedi.', type: 'error' })
      return
    }
    let imageUrl = null
    let finalText = text
    if (attachedImage) {
      try {
        imageUrl = await toDataUrl(attachedImage)
      } catch (err) {
        setToast({ message: 'Gorsel okunamadi.', type: 'error' })
        return
      }
    }
    appendMessage({ role: 'user', content: finalText, image: imageUrl, files: attachedFiles.length > 0 ? attachedFiles : undefined })
    const hasFiles = attachedFiles.length > 0
    wsRef.current.send(JSON.stringify({ type: 'chat', message: (attachedImage || hasFiles) ? { text: finalText, image: imageUrl, files: attachedFiles } : finalText, effort }))
    if (typeof overrideText !== 'string') setInput('')
    setAttachedFiles([])
    if (attachedPreview) URL.revokeObjectURL(attachedPreview)
    setAttachedImage(null)
    setAttachedPreview(null)
    setThinking(true)
    setLastError(null)
    setAutoScroll(true)

    // Overall safety timeout: if the backend never replies (hang, stall,
    // slow stream), stop showing dots and show an error instead.
    if (thinkingTimeoutRef.current) clearTimeout(thinkingTimeoutRef.current)
    thinkingTimeoutRef.current = setTimeout(() => {
      thinkingTimeoutRef.current = null
      setThinking(false)
      setLastError('Yanıt alınamadı, sunucu çok yavaş veya yanıt vermiyor. Lütfen tekrar deneyin.')
      setToast({ message: 'Yanıt alınamadı, lütfen tekrar deneyin.', type: 'error' })
    }, 110000)
  }

  const createNewChat = () => {
    const newId = `conv_${Date.now()}`
    setConversations(prev => [{ id: newId, title: DEFAULT_CONV_TITLE, messages: [] }, ...prev])
    setActiveConvId(newId)
    setDrawerOpen(false)
    setAutoScroll(true)
  }

  const loadConversation = useCallback((id) => {
    setActiveConvId(id)
    setDrawerOpen(false)
    setAutoScroll(true)
    setLastError(null)
  }, [])

  const deleteConv = (e, id) => {
    e.stopPropagation()
    setConversations(prev => {
      const next = prev.filter(c => c.id !== id)
      if (next.length === 0) {
        const fresh = { id: `conv_${Date.now()}`, title: DEFAULT_CONV_TITLE, messages: [] }
        setActiveConvId(fresh.id); return [fresh]
      }
      if (activeConvId === id) setActiveConvId(next[0].id)
      return next
    })
  }

  const logout = () => {
    localStorage.removeItem(ACCESS_CODE_KEY)
    isMountedRef.current = false
    clearTimeout(reconnectRef.current)
    if (wsRef.current) {
      wsRef.current.closedByUser = true
      wsRef.current.close()
      wsRef.current = null
    }
    setAuthUser(null)
    setConnected(false)
    setLastError(null)
    setConversations([{ id: `conv_${Date.now()}`, title: DEFAULT_CONV_TITLE, messages: [] }])
    setActiveConvId(`conv_${Date.now()}`)
  }

  const retryConnection = () => {
    setLastError(null)
    connectWS()
  }

  // Respond to a pending permission request (allow / deny). Sends
  // { type: "permission_response", tool_call_id, allowed } so the backend
  // can unblock the paused agent (120s timeout on server side).
  const respondPermission = async (allowed) => {
    if (!pendingPermission) return
    const { tool_call_id } = pendingPermission
    setPendingPermission(null)
    try {
      wsRef.current?.send(JSON.stringify({ type: 'permission_response', tool_call_id, allowed }))
      setToast({ message: allowed ? 'İzin verildi, komut çalışıyor.' : 'İzin reddedildi.', type: allowed ? 'success' : 'info' })
    } catch { setToast({ message: 'İzin yanıtı gönderilemedi.', type: 'error' }) }
  }

  // ─── MODEL LISTESI (sadece kullanicagimiz saglayicilar: groq, gemini, nvidia) ──
  const fetchModels = async () => {
    try {
      const res = await authFetch(`${API_URL}/api/models`, {
        method: 'GET', headers: { 'Content-Type': 'application/json' }
      })
      const d = await res.json()
      if (res.ok && d.success && Array.isArray(d.models)) {
        const allowed = { groq: true, gemini: true, nvidia: true }
        const list = d.models.filter(m => allowed[m.provider] && m.supports_chat && m.is_working)
        // Ayni model birden fazla saglayicida varsa bir kez listele, sirala
        const uniq = []
        const seen = new Set()
        for (const m of list) {
          if (!seen.has(m.name)) { seen.add(m.name); uniq.push(m) }
        }
        setModels(uniq)
      }
    } catch {}
  }

  const refreshModels = async () => {
    try {
      await authFetch(`${API_URL}/api/models/refresh`, { method: 'POST', headers: { 'Content-Type': 'application/json' } })
    } catch {}
    await fetchModels()
  }

  const fetchFeatures = async () => {
    try {
      const res = await authFetch(`${API_URL}/api/features`, { method: 'GET', headers: { 'Content-Type': 'application/json' } })
      const d = await res.json()
      if (res.ok && d.success && Array.isArray(d.features)) setFeatures(d.features)
    } catch {}
  }

  const selectModel = async (m) => {
    setSelectedModel(m)
    try {
      const res = await authFetch(`${API_URL}/api/models/select`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ provider: m.provider, model: m.name })
      })
      if (!res.ok) throw new Error('Model secilemedi.')
      setToast({ message: `Model secildi: ${m.name}`, type: 'success' })
    } catch { setToast({ message: 'Model secilemedi.', type: 'error' }) }
  }

  // Model tier (hızlı / orta / ağır) — UI'de etiketlemek için
  const modelTierLabel = (m) => {
    const n = (m.name || '').toLowerCase()
    if (n.includes('120b') || n.includes('ultra') || n.includes('pro') || n.includes('nemotron-3-ultra') || n.includes('gpt-oss') || n.includes('claude')) return 'Ağır'
    if (n.includes('8b') || n.includes('instant') || n.includes('flash') || n.includes('lightning') || n.includes('nemotron-3.5-lightning')) return 'Hızlı'
    return 'Orta'
  }
  const modelTierColor = (t) => t === 'Hızlı' ? 'var(--accent)' : t === 'Ağır' ? 'var(--red)' : 'var(--text-soft)'

  if (authChecking) return (
    <div className="sd-login">
      <div className="sd-login-mark">A</div>
      <div className="sd-login-title">ALES</div>
      <div className="sd-login-sub">Oturum doğrulanıyor…</div>
    </div>
  )

  if (!authUser) return <LoginScreen onAuthenticated={u => setAuthUser(u)} />

  return (
    <div className="app-shell sd-shell">
      {/* Drawer (mobile overlay) */}
      <div className={`sd-drawer ${drawerOpen ? 'open' : ''}`} role="navigation" aria-label="Gezinti menüsü">
        <div className="sd-drawer-header">
          <div className="sd-brand-row">
            <div className="sd-brand-mark">A</div>
            <div className="sd-brand-name">ALES</div>
          </div>
          <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 10 }}>
            <button className="sd-btn sd-btn-ghost" onClick={() => { setDrawerOpen(false); setShowSettings(true) }} style={{ flex: 1, minHeight: 44 }}>
              <Icon name="settings" size={18} /> Ayarlar
            </button>
            <button className="sd-btn sd-btn-primary" onClick={createNewChat} style={{ minHeight: 44 }}>
              <Icon name="send" size={18} /> Yeni sohbet
            </button>
          </div>
        </div>
        <div className="sd-drawer-divider" />
        <div className="sd-drawer-section-title">Geçmiş</div>
        <div className="sd-drawer-list">
          {conversations.map(c => (
            <div key={c.id} className={`sd-drawer-item ${c.id === activeConvId ? 'active' : ''}`}
              onClick={() => { loadConversation(c.id) }}>
              <span className="sd-drawer-item-title">{c.title}</span>
              <button className="sd-drawer-item-del" onClick={e => deleteConv(e, c.id)} title="Sil" aria-label="Sohbeti sil">
                <Icon name="delete" size={14} />
              </button>
            </div>
          ))}
          <div className="sd-drawer-divider" />
          <div className="sd-drawer-section-title">Hafıza</div>
          <div className="sd-drawer-item" onClick={() => { setDrawerOpen(false); setMemoryOpen(true) }}>
            <Icon name="list" size={18} /> Hafıza
          </div>
          <div className="sd-drawer-divider" />
          <div className="sd-drawer-section-title">Projeler</div>
          <div className="sd-drawer-item" onClick={() => { setDrawerOpen(false); setShowProjects(true) }}>
            <Icon name="file" size={18} /> Projeler
          </div>
          <div className="sd-drawer-item" onClick={() => { setDrawerOpen(false); setShowTodos(true) }}>
            <Icon name="check" size={18} /> Görevler
          </div>
          <div className="sd-drawer-divider" />
          <div className="sd-drawer-section-title">Zamanlama</div>
          <div className="sd-drawer-item" onClick={() => { setDrawerOpen(false); setShowSchedules(true) }}>
            <Icon name="list" size={18} /> Zamanli gorevler
          </div>
          <div className="sd-drawer-item" onClick={() => { setDrawerOpen(false); setShowNotifications(true) }}>
            <Icon name="star" size={18} /> Bildirimler
          </div>
          <div className="sd-drawer-divider" />
          <div className="sd-drawer-section-title">ALES</div>
          <div className="sd-drawer-item" onClick={() => { setDrawerOpen(false); setShowFeatures(true) }}>
            <Icon name="star" size={18} /> Ozellikler
          </div>
          <div className="sd-drawer-item" onClick={() => { setDrawerOpen(false); setTourOpen(true); setTourStep(null) }}>
            <Icon name="compass" size={18} /> Gezinti
          </div>
        </div>
      </div>

      {drawerOpen && <div className="sd-drawer-backdrop" onClick={() => setDrawerOpen(false)} />}

      {showSettings && <SettingsModal accessCode={authUser.access_code} onClose={() => setShowSettings(false)} selectedModel={selectedModel} models={models} onRefreshModels={refreshModels} />}
      {memoryOpen && <MemoryModal onClose={() => setMemoryOpen(false)} />}
      {showProjects && <ProjectsModal onClose={() => setShowProjects(false)} />}
      {showTodos && <TodosModal onClose={() => setShowTodos(false)} />}
      {showSchedules && <SchedulesModal onClose={() => setShowSchedules(false)} />}
      {showNotifications && <NotificationsModal onClose={() => setShowNotifications(false)} />}
      {showFeatures && <FeatureExplorer onClose={() => setShowFeatures(false)} features={features} />}
      {tourOpen && <TourModal onClose={() => setTourOpen(false)} />}
      {toast && <Toast open message={toast.message} type={toast.type} onClose={() => setToast(null)} />}

      {/* Main: header fixed, messages scroll */}
      <header className="sd-topbar">
        <button className="sd-btn sd-btn-ghost" onClick={() => setDrawerOpen(true)} style={{ minHeight: 44, minWidth: 44, padding: 0 }} aria-label="Menü">
          <Icon name="menu" size={20} />
        </button>
        <div className="sd-brand">
          <div className="sd-brand-mark">A</div>
          <div className="sd-brand-name">ALES</div>
        </div>
        <div className={`sd-status-pill ${connected ? 'ok' : 'warn'}`}>
          <span className={`sd-status-dot ${connected ? 'on' : ''}`}></span>
          {connected ? 'Bağlı' : lastError ? 'Bağlantı hatası' : 'Bağlanıyor…'}
        </div>
        {features.length > 0 && (
          <button className="sd-btn sd-btn-ghost" onClick={() => setShowFeatures(true)} style={{ minHeight: 44 }} aria-label="ALES ozellikleri">
            <Icon name="star" size={18} color="var(--accent)" />
            <span className="sd-features-label">{features.length} benzersiz ALES ozelligi</span>
          </button>
        )}
        <button className="sd-btn sd-btn-ghost" onClick={createNewChat} style={{ minHeight: 44, minWidth: 44, padding: 0 }} aria-label="Yeni sohbet">
          <Icon name="send" size={20} />
        </button>
      </header>

      {lastError && (
        <div className="sd-banner" role="alert">
          <div className="sd-banner-lead">
            <div className="sd-banner-icon"><Icon name="alert-circle" size={18} color="var(--red)" /></div>
            <div className="sd-banner-message">{lastError}</div>
          </div>
          <div className="sd-banner-actions">
            <button className="sd-btn sd-btn-ghost" onClick={() => setLastError(null)}>Kapat</button>
            <button className="sd-btn sd-btn-primary" onClick={retryConnection}>Yeniden deney</button>
          </div>
        </div>
      )}

      {/* Permission request bar (backend waits up to 120s for allow/deny) */}
      {pendingPermission && (
        <div className="sd-banner" role="alert" style={{ background: 'var(--accent-glass)', border: '1px solid var(--accent)', color: 'var(--text)' }}>
          <div className="sd-banner-lead">
            <div className="sd-banner-icon"><Icon name="alert-circle" size={18} color="var(--accent)" /></div>
            <div className="sd-banner-message" style={{ fontWeight: 600, fontSize: 'var(--text-sm)' }}>
              İzin isteniyor: <span style={{ fontFamily: 'var(--font-mono)', fontSize: 'var(--text-xs)', color: 'var(--text-soft)' }}>{pendingPermission.command}</span>
              <div style={{ fontSize: 'var(--text-xs)', color: 'var(--text-soft)', marginTop: 2 }}>{pendingPermission.reason}</div>
            </div>
          </div>
          <div className="sd-banner-actions">
            <button className="sd-btn sd-btn-ghost" onClick={() => respondPermission(false)}>Reddet</button>
            <button className="sd-btn sd-btn-primary" onClick={() => respondPermission(true)}>Bir kez izin ver</button>
          </div>
        </div>
      )}

      <div className="sd-chat-wrap">
        <div className="sd-messages" ref={messagesRef} onScroll={handleScroll}>
          {messages.length === 0 && !thinking && !lastError && (
            <div className="sd-empty">
              <div className="sd-empty-mark chat"><Icon name="chat" size={30} /></div>
              <div className="sd-empty-greeting">{getGreeting()}</div>
            </div>
          )}
          {messages.map((m, i) => (
            <div key={i} className={`sd-msg-row ${m.role}`}>
              {m.role === 'user'
                ? (<div className="sd-msg-bubble-user">
                    {m.image && <img src={m.image} className="sd-msg-image" alt="Yuklenen gorsel" />}
                    {m.image ? m.content.replace(/\[Ekli gorsel: [^\]]+\]/g, '').trim() : m.content}
                  </div>)
                : m.kind === 'thought'
                ? (<div className="sd-thought"><Icon name="info" size={14} color="var(--text-soft)" /> {m.content}</div>)
                : m.kind === 'tool_call'
                ? (<div className="sd-tool-card"><div className="sd-tool-head"><Icon name="terminal" size={14} color="var(--accent)" /><span className="sd-tool-name">{m.tool}</span><span className="sd-tool-chip">Çağrı</span></div>{m.args != null ? (<div className="sd-tool-args"><pre>{typeof m.args === 'string' ? m.args : JSON.stringify(m.args, null, 2)}</pre></div>) : null}</div>)
                : m.kind === 'tool_result'
                ? (<div className="sd-tool-card"><div className="sd-tool-head"><Icon name="file" size={14} color="var(--text-soft)" /><span className="sd-tool-name">{m.tool}</span><span className="sd-tool-chip sd-tool-chip-ok">Sonuç</span></div><div className="sd-tool-result"><pre>{m.result}</pre></div></div>)
                : m.kind === 'tool_denied'
                ? (<div className="sd-tool-card sd-tool-card-denied"><div className="sd-tool-head"><Icon name="alert-circle" size={14} color="var(--red)" /><span className="sd-tool-name">{m.tool}</span><span className="sd-tool-chip sd-tool-chip-denied">Reddedildi</span></div><div className="sd-tool-result"><pre>{m.reason || 'İşlem reddedildi.'}</pre></div></div>)
                : m.kind === 'tool_error'
                ? (<div className="sd-tool-card sd-tool-card-denied"><div className="sd-tool-head"><Icon name="alert-circle" size={14} color="var(--red)" /><span className="sd-tool-name">{m.tool}</span><span className="sd-tool-chip sd-tool-chip-denied">Hata</span></div><div className="sd-tool-result"><pre>{m.error || 'Araç hatası.'}</pre></div></div>)
                : (<div className="sd-msg-bubble-assistant" dangerouslySetInnerHTML={{ __html: renderMarkdown(m.content) }} />)
              }
            </div>
          ))}
          {thinking && (
            <div className="sd-msg-row assistant">
              <div className="sd-typing">
                <span className="sd-typing-dot" />
                <span className="sd-typing-dot" />
                <span className="sd-typing-dot" />
              </div>
            </div>
          )}
          <div ref={bottomRef} />
        </div>

        {/* Scroll-to-bottom button (floating, shown when not at bottom) */}
        {!autoScroll && messages.length > 0 && (
          <button className="sd-scroll-bottom" onClick={() => { setAutoScroll(true); scrollToBottom() }} title="Aşağıya git" aria-label="Aşağıya git">
            <Icon name="send" size={16} />
          </button>
        )}

        <div className="sd-composer-wrap">
          <div className="sd-composer-box">
            {/* Güç / Effort + Model seçici satiri — ozellestirilmis tasarim */}
            <div className="sd-composer-controls">
              <div className="sd-control-group">
                <span className="sd-control-label">Güç</span>
                <select className="sd-control-select" value={effort} onChange={e => setEffort(e.target.value)} disabled={!connected}>
                  <option value="dusuk">Düşük — hızlı, kararlı</option>
                  <option value="orta">Orta — dengeleyici</option>
                  <option value="yuksek">Yüksek — kaliteli</option>
                  <option value="max">Max — en güçlü model</option>
                  <option value="xhigh">XHigh — çok yüksek</option>
                  <option value="ultra">Ultra — maksimum</option>
                  <option value="code">Kod — kod odaklı</option>
                </select>
              </div>
              <div className="sd-control-group">
                <span className="sd-control-label">Model</span>
                <select className="sd-control-select" value={selectedModel ? selectedModel.name : ''} onChange={async (e) => {
                  const val = e.target.value
                  if (!val) { setSelectedModel(null); try { await authFetch(`${API_URL}/api/models/select`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ provider: '', model: '' }) }); setToast({ message: 'Model sıfırlandı (otomatik zincir).', type: 'success' }) } catch {}; return }
                  const m = models.find(x => x.name === val)
                  if (m) selectModel(m)
                }} disabled={!connected || models.length === 0}>
                  <option value="">Model seçin</option>
                  {models.map(m => (
                    <option key={m.name} value={m.name}>
                      {m.name} ([{modelTierLabel(m)}])
                    </option>
                  ))}
                </select>
              </div>
              <span className="sd-control-status">{connected ? '● Bağlı' : '○ Bağlanıyor…'}</span>
            </div>
            {attachedImage && (
              <div className="sd-composer-attachment" style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 6 }}>
                <img src={attachedPreview} alt="" style={{ width: 34, height: 34, borderRadius: 6, objectFit: 'cover' }} />
                <button className="sd-btn sd-btn-ghost" onClick={removeAttachment} style={{ minHeight: 28, padding: '0 6px' }}>
                  <Icon name="close" size={14} />
                </button>
              </div>
            )}
            {attachedFiles.length > 0 && (
              <div className="sd-files-area" style={{ width: '100%', marginTop: 6 }}>
                {attachedFiles.map(f => (
                  <div key={f.name} className="sd-file-chip">
                    <span className="sd-file-chip-name">{f.name}</span>
                    <span className="sd-file-chip-size">· {fmtSize(f.size)}</span>
                    <button className="sd-chip-remove" onClick={() => removeFile(f.name)} title="Çıkar" aria-label="Çıkar">
                      <Icon name="close" size={12} />
                    </button>
                  </div>
                ))}
              </div>
            )}
            <label htmlFor="ales-image-input" className="sd-btn sd-btn-ghost" title="Resim ekle" style={{ minHeight: 44, minWidth: 44, padding: 0, marginLeft: 4 }}>
              <Icon name="file" size={18} />
              <input id="ales-image-input" type="file" accept="image/*" style={{ display: 'none' }} onChange={attachImage} />
            </label>
            <label htmlFor="ales-file-input" className="sd-btn sd-btn-ghost" title="Dosya ekle" style={{ minHeight: 44, minWidth: 44, padding: 0, marginLeft: 4 }}>
              <Icon name="file" size={18} />
              <input id="ales-file-input" type="file" style={{ display: 'none' }} onChange={attachFile} />
            </label>
            <button className="sd-btn sd-btn-ghost" onClick={startVoice} title="Konusarak yaz (tarayici destekliyorsa)" style={{ minHeight: 44, minWidth: 44, padding: 0, marginLeft: 4 }}>
              <Icon name="mic" size={18} />
            </button>
            <textarea
              className="sd-composer-input"
              value={input}
              onChange={e => setInput(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendMessage() } }}
              placeholder={connected ? "ALES'e sor" : 'Bağlanıyor…'}
              disabled={!connected}
              rows={1}
              style={{ resize: 'none', minHeight: 44, maxHeight: 120, overflowY: 'auto' }}
            />
            <button className="sd-btn sd-btn-primary" onClick={() => sendMessage()}
              disabled={!connected || (!input.trim() && !attachedImage && attachedFiles.length === 0)} style={{ minHeight: 44, minWidth: 44, padding: 0 }} aria-label="Gönder">
              <Icon name="send" size={16} />
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
