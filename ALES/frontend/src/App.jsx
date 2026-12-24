import { useState, useEffect, useRef, useCallback, useMemo } from 'react'

const isElectron = typeof window !== 'undefined' && window.ales?.isElectron
const isLocalDev = typeof window !== 'undefined' && window.location.port === '5173'
const isCloud = typeof window !== 'undefined' && window.location.protocol !== 'file:' && !isElectron && !isLocalDev
const backendHost = (typeof window !== 'undefined' && window.location.hostname) || 'localhost'
const API_URL = isCloud ? window.location.origin : `http://${backendHost}:8000`
const WS_URL = isCloud ? window.location.origin.replace(/^http/, 'ws') + '/ws' : `ws://${backendHost}:8000/ws`

const ACCESS_CODE_KEY = 'ales_access_code'
const CONV_STORAGE_KEY = 'ales_conversations_v2'
const SETTINGS_STORAGE_KEY = 'ales_settings_v1'
const DEFAULT_CONV_TITLE = 'Yeni sohbet'

// Provider configuration
const PROVIDERS = [
  { id: 'groq', name: 'GROQ', key: 'groq_key', placeholder: 'gsk_...', free: true, models: ['openai/gpt-oss-120b', 'moonshotai/kimi-k2-instruct', 'llama-3.3-70b-versatile', 'qwen/qwen3-32b'] },
  { id: 'gemini', name: 'GEMINI', key: 'gemini_key', placeholder: 'AIza...', free: true, models: ['gemini-2.0-flash', 'gemini-1.5-pro', 'gemini-1.5-flash'] },
  { id: 'openrouter', name: 'OPENROUTER', key: 'openrouter_key', placeholder: 'sk-or-...', free: true, models: ['qwen/qwen3-72b', 'qwen/qwen3-32b', 'google/gemini-flash-1.5', 'meta-llama/llama-3.1-70b'] },
  { id: 'nvidia', name: 'NVIDIA NIM', key: 'nvidia_key', placeholder: 'nvapi-...', free: true, models: ['nvidia/nemotron-3.5-lightning-30b-a3b', 'nvidia/nemotron-3-ultra-550b-a55b'] },
  { id: 'cerebras', name: 'CEREBRAS', key: 'cerebras_key', placeholder: 'csk-...', free: true, models: ['llama3.1-70b', 'llama3.1-8b'] },
  { id: 'sambanova', name: 'SAMBANOVA', key: 'sambanova_key', placeholder: 'sn-...', free: true, models: ['Meta-Llama-3.1-70B-Instruct', 'Meta-Llama-3.1-8B-Instruct'] },
  { id: 'openai', name: 'OPENAI', key: 'openai_key', placeholder: 'sk-...', free: false, models: ['gpt-4o-mini', 'gpt-4o', 'gpt-4-turbo'] },
]

const MODES = [
  { id: 'task', label: 'Hızlı görev', desc: 'Maksimum hız. Cerebras + Groq (küçük, hızlı modeller).', chain: ['fast', 'fallback'], fastPath: true },
  { id: 'cheat', label: 'Derin', desc: 'Derin analiz için DeepSeek V4 öncelikli; görsel Gemini, kod Qwen.', chain: ['unrestricted', 'fallback'], fastPath: true },
  { id: 'auto', label: 'Otomatik', desc: 'Görev tipine göre uygun modele yönlendirilir (varsayılan).', chain: ['fast', 'fallback'], fastPath: true },
  { id: 'multi', label: 'Çoklu model', desc: 'Birden fazla model aynı anda çağrılır, en iyi yanıt seçilir.', chain: ['fast', 'fallback', 'code', 'vision'], fastPath: true, multi: true },
  { id: 'performance', label: 'Performans', desc: 'Ağır yerel modüller kapatılır; işler bulut API\'lerine kaydırılır.', chain: ['fast', 'fallback'], fastPath: true },
  { id: 'heavy', label: 'Ağır modeller', desc: 'En güçlü modeller paralel çalışır. Fast Path kapalı, meclis açık.', chain: ['heavy', 'unrestricted', 'vision'], fastPath: false, multi: true },
  { id: 'council', label: 'Meclis', desc: 'Birden fazla modele aynı anda sorulur, bir model sonuçları değerlendirir.', chain: ['heavy', 'unrestricted', 'fallback'], fastPath: false, multi: true },
  { id: 'big_ales', label: 'Büyük ALES', desc: 'Büyük orkestrator (Puter üzerinden, API anahtarı gerekmez).', chain: ['fast', 'fallback'], fastPath: false },
]

// Selamla: gunune gore uygun turkce selam dondurur (TASARIM.MD 4.B)
const getGreeting = () => {
  const h = new Date().getHours()
  if (h < 12) return 'Günaydın'
  if (h < 18) return 'Tünaydın'
  return 'İyi akşamlar'
}

// Ana ekran kisayollari (TASARIM.MD 4.B)
const SHORTCUTS = [
  { id: 'chat', label: 'Sohbet', hint: 'ALES ile sohbete basla', message: 'Merhaba ALES, sohbete baslayalim.' },
  { id: 'work', label: 'İş', hint: 'Is ortağı olarak calis', message: 'Is ortağı olarak bir gorev icin plus-eksi-risk-i ilk adim degerlendirmesi yap.' },
  { id: 'research', label: 'Araştır', hint: 'Derin arastirma yap', message: 'Bir konuda derin arastirma yap ve kaynak linklerini belirt.' },
  { id: 'task', label: 'Görev ver', hint: 'Gorev olustur ve takip et', message: 'Bir gorev olustur ve adimlari kaydet.' },
]

function authFetch(url, opts = {}) {
  return fetch(url, { ...opts, headers: { ...(opts.headers || {}) } })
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
  html = html.replace(/_([^_]+)_/g, '<em>$1</em>')
  html = html.replace(/~~([^~]+)~~/g, '<del>$1</del>')
  html = html.replace(/^### (.*$)/gm, '<h3>$1</h3>')
  html = html.replace(/^## (.*$)/gm, '<h2>$1</h2>')
  html = html.replace(/^# (.*$)/gm, '<h1>$1</h1>')
  html = html.replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
  html = html.replace(/\n/g, '<br>')
  return html
}

// ─── LOGIN SCREEN (Skydive) ────────────────────────────────────────────────
function LoginScreen({ onAuthenticated }) {
  const [accessCode, setAccessCode] = useState('')
  const [registerMode, setRegisterMode] = useState(false)
  const [groqKey, setGroqKey] = useState('')
  const [geminiKey, setGeminiKey] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const handleLogin = async (e) => {
    e.preventDefault()
    const code = accessCode.trim()
    if (!code) { setError('Erişim kodunu girin.'); return }
    setLoading(true); setError('')
    try {
      if (registerMode) {
        const res = await authFetch(`${API_URL}/api/profile/save`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ access_code: code, keys: { groq_key: groqKey.trim(), gemini_key: geminiKey.trim() } })
        })
        const data = await res.json()
        if (data.ok || data.success) {
          localStorage.setItem(ACCESS_CODE_KEY, code)
          onAuthenticated({ access_code: code, name: data.name || `PROFIL_${code}` })
        } else { setError(data.error || 'Profil oluşturulamadı.') }
      } else {
        const res = await authFetch(`${API_URL}/api/profile/load`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ access_code: code })
        })
        const data = await res.json()
        if (res.ok && (data.success || data.ok)) {
          localStorage.setItem(ACCESS_CODE_KEY, code)
          onAuthenticated({ access_code: code, name: data.name || `PROFIL_${code}` })
        } else { setError(data.error || 'Geçersiz erişim kodu.') }
      }
    } catch { setError('Sunucuya bağlanılamadı.') }
    finally { setLoading(false) }
  }

  return (
    <div className="sd-login">
      <form className="sd-login-panel sd-card" onSubmit={handleLogin}>
        <div className="sd-login-header">
          <div className="sd-login-mark">A</div>
          <div className="sd-login-title">ALES</div>
          <div className="sd-login-sub">{registerMode ? 'Yeni bir erişim kodu oluştur.' : 'Erişim kodunuzla giriş yapın.'}</div>
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <div className="form-group">
            <label className="form-label">Erişim kodu</label>
            <input className="sd-input" type="password" placeholder="Erişim kodunuz..."
              value={accessCode} onChange={e => setAccessCode(e.target.value)} autoFocus />
          </div>
          {registerMode && (<>
            <div className="form-group">
              <label className="form-label">Groq API anahtarı</label>
              <input className="sd-input" type="password" placeholder="gsk_..."
                value={groqKey} onChange={e => setGroqKey(e.target.value)} />
            </div>
            <div className="form-group">
              <label className="form-label">Gemini API anahtarı</label>
              <input className="sd-input" type="password" placeholder="AIza..."
                value={geminiKey} onChange={e => setGeminiKey(e.target.value)} />
            </div>
          </>)}
        </div>
        {error && <div className="sd-badge sd-badge-danger" style={{ marginBottom: 10 }}>{error}</div>}
        <button type="submit" className="sd-btn sd-btn-primary" disabled={loading || !accessCode.trim()} style={{ width: '100%' }}>
          {loading ? 'Doğrulanıyor...' : registerMode ? 'Kodu oluştur' : 'Giriş yap'}
        </button>
        <button type="button" className="sd-btn sd-btn-ghost" style={{ width: '100%', marginTop: 8 }}
          onClick={() => { setRegisterMode(!registerMode); setError('') }}>
          {registerMode ? '← Zaten bir kodum var' : 'Yeni erişim kodu oluştur'}
        </button>
      </form>
    </div>
  )
}

// ─── PERMISSION MODAL (Skydive) ────────────────────────────────────────────
function PermissionModal({ command, onAllow, onDeny }) {
  return (
    <div className="modal-backdrop sd-modal">
      <div className="sd-card sd-permission-card">
        <div className="sd-panel-header">
          <div className="sd-panel-title">İzin gerekli</div>
          <div className="sd-badge sd-badge-danger">Komut çalıştırma</div>
        </div>
        <div style={{ fontSize: 12, color: 'var(--ink-soft)', marginBottom: 10, fontFamily: 'var(--font-sans)' }}>
          ALES şu komutu çalıştırmak istiyor:
        </div>
        <div className="sd-input" style={{ fontSize: 11, padding: 8, whiteSpace: 'pre-wrap', wordBreak: 'break-all', marginBottom: 12 }}>
          {command}
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button className="sd-btn sd-btn-ghost" onClick={onDeny} style={{ flex: 1 }}>🚫 Reddet</button>
          <button className="sd-btn sd-btn-primary" onClick={onAllow} style={{ flex: 1 }}>✅ İzin ver</button>
        </div>
      </div>
    </div>
  )
}

// ─── SETTINGS MODAL (Skydive) ──────────────────────────────────────────────
function SettingsModal({ accessCode, onClose }) {
  const [activeTab, setActiveTab] = useState('providers')
  const [keys, setKeys] = useState({ groq_key:'', gemini_key:'', openrouter_key:'', nvidia_key:'', cerebras_key:'', sambanova_key:'', openai_key:'' })
  const [mode, setMode] = useState('auto')
  const [customModel, setCustomModel] = useState('')
  const [maxTurns, setMaxTurns] = useState('15')
  const [autoCompactThreshold, setAutoCompactThreshold] = useState('0.70')
  const [debugLogs, setDebugLogs] = useState(false)
  const [tokenTracking, setTokenTracking] = useState(true)
  const [autoSave, setAutoSave] = useState(true)
  const [saving, setSaving] = useState(false)
  const [msg, setMsg] = useState('')
  const [showKey, setShowKey] = useState({})

  const handleSave = async (e) => {
    e.preventDefault(); setSaving(true); setMsg('')
    try {
      const nonEmpty = {}
      Object.entries(keys).forEach(([k,v]) => { if (v.trim()) nonEmpty[k] = v.trim() })
      const configData = { ...nonEmpty, mode }
      if (customModel.trim()) configData.model = customModel.trim()
      configData.max_turns = parseInt(maxTurns, 10) || 15
      configData.compact_threshold = parseFloat(autoCompactThreshold) || 0.70
      configData.debug_logs = debugLogs
      configData.token_tracking = tokenTracking
      configData.auto_save = autoSave
      if (accessCode && Object.keys(nonEmpty).length > 0) {
        await authFetch(`${API_URL}/api/profile/save`, {
          method:'POST', headers:{'Content-Type':'application/json'},
          body: JSON.stringify({ access_code: accessCode, keys: nonEmpty })
        })
      }
      if (Object.keys(configData).length > 0) {
        await authFetch(`${API_URL}/config`, {
          method:'POST', headers:{'Content-Type':'application/json'},
          body: JSON.stringify(configData)
        })
      }
      setMsg('✅ Ayarlar kaydedildi.')
      setKeys({ groq_key:'', gemini_key:'', openrouter_key:'', nvidia_key:'', cerebras_key:'', sambanova_key:'', openai_key:'' })
    } catch { setMsg('❌ Kayıt hatası.') }
    finally { setSaving(false) }
  }

  const tabs = [
    { id: 'providers', label: 'Sağlayıcılar' },
    { id: 'models', label: 'Modeller & modlar' },
    { id: 'advanced', label: 'Gelişmiş' },
  ]

  return (
    <div className="modal-backdrop sd-modal" onClick={onClose}>
      <div className="sd-card" style={{ maxWidth: 620, maxHeight: '92vh', overflow: 'hidden', display: 'flex', flexDirection: 'column' }} onClick={e => e.stopPropagation()}>
        <div className="sd-panel-header">
          <div className="sd-panel-title">Ayarlar</div>
          <button className="sd-btn sd-btn-ghost" onClick={onClose} style={{ padding: '4px 8px', fontSize: 11 }}>✕</button>
        </div>
        <div style={{ display: 'flex', gap: 0, borderBottom: '1px solid var(--sd-border-dim)', marginBottom: 8 }}>
          {tabs.map(t => (
            <button key={t.id} type="button" className={`sd-btn ${activeTab === t.id ? 'sd-btn-primary' : 'sd-btn-ghost'}`}
              onClick={() => setActiveTab(t.id)} style={{ flex: 1, padding: '6px 8px', fontSize: 11, textAlign: 'left' }}>
              {t.label}
            </button>
          ))}
        </div>
        <div style={{ overflowY: 'auto', padding: 10, flex: 1 }}>
          <form onSubmit={handleSave} style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>

            {activeTab === 'providers' && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                <div style={{ fontSize: 11, color: 'var(--ink-dim)', fontFamily: 'var(--font-sans)', marginBottom: 4 }}>
                  Bırakılan alanlar güncellenmez. Anahtarlar sunucuda şifreli saklanır.
                </div>
                {PROVIDERS.map(p => (
                  <div key={p.id} className="sd-provider-chip">
                    <div className={`sd-provider-dot ${showKey[p.key] ? 'ok' : 'warn'}`} />
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ fontFamily: 'var(--font-sans)', fontSize: 11, fontWeight: 700, letterSpacing: '0.05em' }}>
                        {p.name} {p.free && <span style={{ fontSize: 9, background: 'rgba(122, 154, 128, 0.14)', color: 'var(--sage)', padding: '1px 4px', borderRadius: 3, marginLeft: 6 }}>Ücretsiz</span>}
                      </div>
                      <div style={{ fontSize: 10, color: 'var(--ink-dim)', marginTop: 2 }}>{p.models.slice(0, 3).join(', ')}...</div>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                      <input
                        type={showKey[p.key] ? 'text' : 'password'}
                        className="sd-input"
                        style={{ width: 150, fontSize: 10 }}
                        placeholder={p.placeholder}
                        value={keys[p.key]}
                        onChange={e => setKeys(prev => ({ ...prev, [p.key]: e.target.value }))}
                      />
                      <button type="button" className="sd-btn sd-btn-ghost"
                        onClick={() => setShowKey(prev => ({ ...prev, [p.key]: !prev[p.key] }))}
                        style={{ padding: '4px 8px', fontSize: 10 }}>
                        {showKey[p.key] ? '🙈' : '👁️'}
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}

            {activeTab === 'models' && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
                <div>
                  <label className="form-label">Çalışma modu</label>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(130px, 1fr))', gap: 6 }}>
                    {MODES.map(m => (
                      <button key={m.id} type="button"
                        className={`sd-btn ${mode === m.id ? 'sd-btn-primary' : 'sd-btn-ghost'}`}
                        onClick={() => setMode(m.id)}
                        style={{ padding: '8px 10px', textAlign: 'left', fontSize: 10, minHeight: 52, display: 'flex', flexDirection: 'column', justifyContent: 'center', gap: 2 }}>
                        <div style={{ fontWeight: 700, letterSpacing: '0.05em' }}>{m.label}</div>
                        <div style={{ fontSize: 9, color: 'var(--ink-dim)', marginTop: 1 }}>{m.desc}</div>
                      </button>
                    ))}
                  </div>
                </div>
                <div className="form-group">
                  <label className="form-label">Özel model (opsiyonel)</label>
                  <input type="text" className="sd-input" placeholder="orn: qwen/qwen3-72b, llama-3.3-70b-versatile, gemini-2.0-flash..."
                    value={customModel} onChange={e => setCustomModel(e.target.value)} />
                  <div style={{ fontSize: 10, color: 'var(--ink-dim)', marginTop: 3, fontFamily: 'var(--font-sans)' }}>
                    Bırakılırsa modun varsayılan zinciri kullanılır. Sağlayıcı/model formatında yazın.
                  </div>
                </div>
              </div>
            )}

            {activeTab === 'advanced' && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                <div style={{ fontSize: 11, color: 'var(--ink-dim)', fontFamily: 'var(--font-sans)', marginBottom: 4 }}>
                  Gelişmiş ayarlar — sunucuya POST /config ile gönderilir.
                </div>
                <div className="form-group">
                  <label className="form-label">Maksimum ajan turu</label>
                  <input type="number" className="sd-input" placeholder="15" min="1" max="100"
                    value={maxTurns} onChange={e => setMaxTurns(e.target.value)} />
                  <div style={{ fontSize: 10, color: 'var(--ink-dim)', marginTop: 3, fontFamily: 'var(--font-sans)' }}>
                    ReAct döngüsü için maksimum tur sayısı.
                  </div>
                </div>
                <div className="form-group">
                  <label className="form-label">Otomatik sıkıştırma eşiği</label>
                  <input type="number" className="sd-input" placeholder="0.70" step="0.05" min="0.1" max="1"
                    value={autoCompactThreshold} onChange={e => setAutoCompactThreshold(e.target.value)} />
                  <div style={{ fontSize: 10, color: 'var(--ink-dim)', marginTop: 3, fontFamily: 'var(--font-sans)' }}>
                    Kontekst kullanım oranı bu eşiği geçtiğinde otomatik olarak özetlenir.
                  </div>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontFamily: 'var(--font-sans)', fontSize: 11 }}>
                  <input type="checkbox" id="debug_logs" checked={debugLogs} onChange={() => setDebugLogs(!debugLogs)} />
                  <label htmlFor="debug_logs" style={{ cursor: 'pointer' }}>Backend hata ayıklama günlükleri</label>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontFamily: 'var(--font-sans)', fontSize: 11 }}>
                  <input type="checkbox" id="token_tracking" checked={tokenTracking} onChange={() => setTokenTracking(!tokenTracking)} />
                  <label htmlFor="token_tracking" style={{ cursor: 'pointer' }}>Token kullanımı takibi</label>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontFamily: 'var(--font-sans)', fontSize: 11 }}>
                  <input type="checkbox" id="auto_save" checked={autoSave} onChange={() => setAutoSave(!autoSave)} />
                  <label htmlFor="auto_save" style={{ cursor: 'pointer' }}>Otomatik oturum kaydı</label>
                </div>
              </div>
            )}

          </form>
        </div>
        <div style={{ padding: 10, borderTop: '1px solid var(--border-soft)', display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          {msg && <div className={`sd-badge ${msg.startsWith('✅') ? 'sd-badge-ok' : 'sd-badge-danger'}`} style={{ marginRight: 'auto' }}>{msg}</div>}
          <button type="button" className="sd-btn sd-btn-ghost" onClick={onClose} style={{ padding: '6px 12px' }}>Kapat</button>
          <button type="submit" className="sd-btn sd-btn-primary" disabled={saving} style={{ padding: '6px 14px' }}>{saving ? 'Kaydediliyor...' : 'Kaydet'}</button>
        </div>
      </div>
    </div>
  )
}

// ─── TODO SIDEBAR (Skydive) ─────────────────────────────────────────────────
function TodoSidebar({ todos, doneTodos, onClose }) {
  const statusIcon = { pending: '○', in_progress: '◉', done: '✓' }
  const statusColor = { pending: 'var(--ink-dim)', in_progress: 'var(--accent)', done: 'var(--sage)' }
  return (
    <div className="sd-panel todo-panel" style={{ width: 300 }}>
      <div className="sd-panel-header">
        <div className="sd-panel-title">GÖREV LİSTESİ</div>
        <button className="sd-btn sd-btn-ghost" onClick={onClose} style={{ padding: '2px 6px', fontSize: 10 }}>✕</button>
      </div>
      <div style={{ padding: 10 }}>
        {todos.length === 0 ? (
          <div style={{ fontFamily: 'var(--font-sans)', fontSize: 11, color: 'var(--ink-dim)', textAlign: 'center', padding: 20 }}>
            Görev yok.<br/>todo_write ile görev ekleyebilirsin.
          </div>
        ) : (
          <div className="todo-list">
            {todos.map(item => (
              <div key={item.id} className={`sd-card todo-item ${item.status}`} style={{ padding: 8, marginBottom: 6, fontFamily: 'var(--font-sans)', fontSize: 11, display: 'flex', alignItems: 'center', gap: 8 }}>
                <span className="todo-icon" style={{ color: statusColor[item.status] || 'var(--sd-text-dim)', fontWeight: 700 }}>
                  {statusIcon[item.status] || '○'}
                </span>
                <span className="todo-text" style={{ flex: 1, textDecoration: item.status === 'done' ? 'line-through' : 'none', color: item.status === 'done' ? 'var(--sd-text-dim)' : 'var(--text-primary)' }}>
                  {item.text}
                </span>
                <span className="sd-badge sd-badge-neutral" style={{ fontSize: 9 }}>{item.status.toUpperCase()}</span>
              </div>
            ))}
          </div>
        )}
        <div style={{ marginTop: 8, fontFamily: 'var(--font-sans)', fontSize: 10, color: 'var(--ink-dim)' }}>
          {doneTodos}/{todos.length} tamamlandı
        </div>
      </div>
    </div>
  )
}

// ─── CONSOLE STEP RENDERER (Skydive) ───────────────────────────────────────
function ConsoleStepList({ steps }) {
  if (!steps || steps.length === 0) return null
  return (
    <div className="console-stream">
      {steps.map((s, idx) => {
        switch (s.kind) {
          case 'thought':
            return (
              <div key={idx} className="sd-terminal-line console-thought">
                <span className="sd-terminal-tag">thought</span>
                <span style={{ flex: 1, fontFamily: 'var(--font-sans)', fontSize: 11, color: 'var(--accent)' }}>{s.text}</span>
              </div>
            )
          case 'tool_call': {
            const name = s.tool
            const argStr = JSON.stringify(s.args || {})
            const short = argStr.length > 140 ? argStr.slice(0, 140) + '…' : argStr
            return (
              <div key={idx} className="sd-terminal-line console-tool">
                <span className="sd-terminal-tag">tool_call</span>
                <span style={{ flex: 1, fontFamily: 'var(--font-sans)', fontSize: 11, color: 'var(--accent)' }}><b>{name}</b>({short})</span>
              </div>
            )
          }
          case 'tool_result':
            return (
              <div key={idx} className="sd-terminal-line console-obs">
                <span className="sd-terminal-tag">observation</span>
                <span style={{ flex: 1, fontFamily: 'var(--font-sans)', fontSize: 10, color: 'var(--sage)' }}>{String(s.text).slice(0, 400)}</span>
              </div>
            )
          case 'success':
            return (
              <div key={idx} className="sd-terminal-line console-success">
                <span className="sd-terminal-tag">success</span>
                <span style={{ flex: 1, fontFamily: 'var(--font-sans)', fontSize: 11, color: 'var(--sage)' }}>{s.text || 'Görev tamamlandı.'}</span>
              </div>
            )
          case 'status':
            return (
              <div key={idx} className="sd-terminal-line console-status">
                <span className="sd-terminal-tag">status</span>
                <span style={{ flex: 1, fontFamily: 'var(--font-sans)', fontSize: 11, color: 'var(--amber)' }}>{s.text}</span>
              </div>
            )
          case 'denied':
            return (
              <div key={idx} className="sd-terminal-line" style={{ color: 'var(--red)' }}>
                <span className="sd-terminal-tag">denied</span>
                <span style={{ flex: 1, fontFamily: 'var(--font-sans)', fontSize: 11, color: 'var(--red)' }}>Reddedildi: <code>{s.text}</code></span>
              </div>
            )
          default: return null
        }
      })}
    </div>
  )
}

// ─── MAIN APP ────────────────────────────────────────────────────
export default function App() {
  const [authChecking, setAuthChecking] = useState(true)
  const [authUser, setAuthUser] = useState(null)
  const [sidebarOpen, setSidebarOpen] = useState(() => typeof window !== 'undefined' ? window.innerWidth > 768 : true)
  const [tab, setTab] = useState('chat')
  const [showSettings, setShowSettings] = useState(false)
  const [showTodos, setShowTodos] = useState(false)
  const [settings, setSettings] = useState(() => {
    try { return JSON.parse(localStorage.getItem(SETTINGS_STORAGE_KEY) || '{}') } catch { return {} }
  })

  useEffect(() => { try { localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(settings)) } catch {} }, [settings])

  const [conversations, setConversations] = useState(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(CONV_STORAGE_KEY) || '[]')
      if (Array.isArray(saved) && saved.length > 0) return saved
    } catch {}
    return [{ id: `conv_${Date.now()}`, title: DEFAULT_CONV_TITLE, messages: [] }]
  })
  const [activeConvId, setActiveConvId] = useState(() => conversations[0]?.id)

  const [input, setInput] = useState('')
  const [connected, setConnected] = useState(false)
  const [thinking, setThinking] = useState(false)
  const [liveSteps, setLiveSteps] = useState([])
  const [agentLog, setAgentLog] = useState([])
  const [permissionReq, setPermissionReq] = useState(null)
  const [todos, setTodos] = useState([])
  const [cancelRequested, setCancelRequested] = useState(false)
  const [reconnecting, setReconnecting] = useState(false)
  const [searchTerm, setSearchTerm] = useState('')
  const [searchResults, setSearchResults] = useState([])

  const wsRef = useRef(null)
  const bottomRef = useRef(null)
  const reconnectRef = useRef(null)
  const liveStepsRef = useRef([])
  const isMountedRef = useRef(true)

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
        if (r.ok && (d.success || d.ok)) setAuthUser({ access_code: savedCode, name: d.name || `PROFIL_${savedCode}` })
        else localStorage.removeItem(ACCESS_CODE_KEY)
      })
      .catch(() => {})
      .finally(() => setAuthChecking(false))
  }, [])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages.length, liveSteps.length, thinking])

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

  const pushStep = useCallback((step) => {
    liveStepsRef.current = [...liveStepsRef.current, step]
    setLiveSteps(liveStepsRef.current)
  }, [])

  const capLog = (log) => log.slice(-500)

  const connectWS = useCallback(async () => {
    if (!authUser || !isMountedRef.current) return
    if (wsRef.current?.readyState === WebSocket.OPEN) return
    setReconnecting(true)
    try {
      // Backend authenticates the socket with a session; get one using the access code.
      let sid = ''
      try {
        const lr = await authFetch(`${API_URL}/api/auth/login`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ access_code: authUser.access_code })
        })
        const ld = await lr.json()
        sid = ld.session_id || ''
      } catch {}
      if (!isMountedRef.current) return
      const ws = new WebSocket(sid ? `${WS_URL}?session_id=${encodeURIComponent(sid)}` : WS_URL)
      wsRef.current = ws
      ws.onopen = () => { if (isMountedRef.current) { setConnected(true); setReconnecting(false) } }
      ws.onclose = () => {
        if (isMountedRef.current) {
          setConnected(false)
          setReconnecting(false)
          if (authUser) reconnectRef.current = setTimeout(connectWS, 3000)
        }
      }
      ws.onerror = () => { ws.close(); setReconnecting(false) }
      ws.onmessage = (e) => {
        try {
          const data = JSON.parse(e.data)
          switch (data.type) {
            case 'thinking':
              setThinking(true)
              setAgentLog(p => capLog([...p, { type: 'thinking', text: data.content, time: Date.now() }]))
              break
            case 'thought':
              setThinking(true)
              pushStep({ kind: 'thought', text: data.content })
              setAgentLog(p => capLog([...p, { type: 'thinking', text: data.content, time: Date.now() }]))
              break
            case 'tool_call':
              pushStep({ kind: 'tool_call', tool: data.tool, args: data.args })
              setAgentLog(p => capLog([...p, { type: 'tool', name: data.tool, args: data.args, time: Date.now() }]))
              break
            case 'tool_result':
              pushStep({ kind: 'tool_result', tool: data.tool, text: data.result })
              setAgentLog(p => capLog([...p, { type: 'result', name: data.tool, text: data.result, time: Date.now() }]))
              break
            case 'tool_denied':
              pushStep({ kind: 'denied', text: data.command })
              setAgentLog(p => capLog([...p, { type: 'denied', command: data.command, time: Date.now() }]))
              break
            case 'permission_request':
              setPermissionReq({ command: data.command, tool_call_id: data.tool_call_id })
              break
            case 'status':
              if (data.content?.includes('tamamlandı') || data.content?.includes('Task completed')) {
                pushStep({ kind: 'success', text: data.content })
              } else {
                pushStep({ kind: 'status', text: data.content })
              }
              setAgentLog(p => capLog([...p, { type: 'status', text: data.content, time: Date.now() }]))
              break
            case 'todos':
              setTodos(data.items || [])
              if (!showTodos && (data.items || []).length > 0) setShowTodos(true)
              break
            case 'response': {
              setThinking(false)
              const snap = liveStepsRef.current
              liveStepsRef.current = []
              setLiveSteps([])
              appendMessage({ role: 'assistant', content: data.content, steps: snap })
              setAgentLog(p => capLog([...p, { type: 'response', text: data.content?.substring(0, 200), time: Date.now() }]))
              break
            }
            case 'error': {
              setThinking(false)
              const snap = liveStepsRef.current
              liveStepsRef.current = []
              setLiveSteps([])
              appendMessage({ role: 'assistant', content: `❌ ${data.content}`, steps: snap })
              break
            }
          }
        } catch {}
      }
    } catch {}
  }, [authUser, appendMessage, pushStep, showTodos])

  useEffect(() => {
    isMountedRef.current = true
    if (authUser) connectWS()
    return () => {
      isMountedRef.current = false
      clearTimeout(reconnectRef.current)
      wsRef.current?.close()
    }
  }, [authUser, connectWS])

  const sendMessage = (overrideText) => {
    const text = (typeof overrideText === 'string' ? overrideText : input).trim()
    if (!text || !wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return
    liveStepsRef.current = []
    setLiveSteps([])
    appendMessage({ role: 'user', content: text })
    setAgentLog(p => capLog([...p, { type: 'user', text, time: Date.now() }]))
    wsRef.current.send(JSON.stringify({ type: 'chat', message: text }))
    if (typeof overrideText !== 'string') setInput('')
    setThinking(true)
    if (tab !== 'chat') setTab('chat')
  }

  const createNewChat = () => {
    const newId = `conv_${Date.now()}`
    setConversations(prev => [{ id: newId, title: DEFAULT_CONV_TITLE, messages: [] }, ...prev])
    setActiveConvId(newId)
    setTab('chat')
    liveStepsRef.current = []
    setLiveSteps([])
    setTodos([])
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'clear' }))
    }
  }

  const runSearch = useCallback((q) => {
    const term = q.toLowerCase().trim()
    setSearchTerm(q)
    if (!term) { setSearchResults([]); return }
    const results = conversations.filter(c =>
      c.title.toLowerCase().includes(term) ||
      c.messages.some(m => m.content.toLowerCase().includes(term))
    )
    setSearchResults(results)
  }, [conversations])

  const loadConversation = useCallback((id) => {
    setActiveConvId(id)
    setTab('chat')
    setSearchTerm('')
    setSearchResults([])
    closeOnMobile()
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

  const handlePermission = (allowed) => {
    if (!permissionReq || !wsRef.current) return
    wsRef.current.send(JSON.stringify({ type: 'permission_response', tool_call_id: permissionReq.tool_call_id, allowed }))
    setPermissionReq(null)
  }

  const cancelAgent = () => {
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return
    setCancelRequested(true)
    wsRef.current.send(JSON.stringify({ type: 'cancel' }))
    setThinking(false)
    setTimeout(() => setCancelRequested(false), 1000)
  }

  const logout = () => {
    localStorage.removeItem(ACCESS_CODE_KEY)
    isMountedRef.current = false
    clearTimeout(reconnectRef.current)
    wsRef.current?.close()
    wsRef.current = null
    setAuthUser(null)
    setConnected(false)
    setConversations([{ id: `conv_${Date.now()}`, title: DEFAULT_CONV_TITLE, messages: [] }])
    setActiveConvId(`conv_${Date.now()}`)
    setLiveSteps([])
    setAgentLog([])
    setTodos([])
    setThinking(false)
    liveStepsRef.current = []
  }

  if (authChecking) return (
    <div className="sd-login">
      <div className="sd-login-panel sd-card">
        <div className="sd-login-header">
          <div className="sd-login-mark">A</div>
          <div className="sd-login-title">ALES</div>
          <div className="sd-login-sub">Oturum doğrulanıyor...</div>
        </div>
      </div>
    </div>
  )

  const closeOnMobile = () => { if (window.innerWidth <= 768) setSidebarOpen(false) }

  if (!authUser) return <LoginScreen onAuthenticated={u => setAuthUser(u)} />

  const doneTodos = todos.filter(t => t.status === 'done').length

  return (
    <div className="app-shell sd-shell">
      {permissionReq && (
        <PermissionModal command={permissionReq.command} onAllow={() => handlePermission(true)} onDeny={() => handlePermission(false)} />
      )}
      {showSettings && <SettingsModal accessCode={authUser.access_code} onClose={() => setShowSettings(false)} />}

      <aside className={`sd-sidebar ${sidebarOpen ? '' : 'collapsed'}`}>
        <div className="sd-sidebar-header">
          <div className="sd-brand-row">
            <div className="sd-brand-mark">A</div>
            {sidebarOpen && <span className="sd-brand-name">ALES</span>}
          </div>
          {sidebarOpen && (
            <button className="sd-btn sd-btn-primary" onClick={createNewChat} style={{ padding: '5px 10px', fontSize: 10, marginTop: 8, width: 'auto' }}>+ Yeni sohbet</button>
          )}
          <div className="sd-vitals" style={{ marginTop: 10 }}>
            <div className={`sd-vital ${connected ? 'on' : 'off'}`}><span className="sd-vital-dot" /></div>
            <div className={`sd-vital ${thinking ? 'warn' : 'on'}`}><span className="sd-vital-dot" /></div>
          </div>
        </div>

        <div className="sd-sidebar-section">
          {sidebarOpen && <div className="sd-sidebar-label">Görünüm</div>}
          <button className={`sd-nav-item ${tab === 'chat' ? 'active' : ''}`} onClick={() => { setTab('chat'); closeOnMobile() }} title="Konsol">
            <span>⌘</span>
            {sidebarOpen && <span>Konsol</span>}
          </button>
          <button className={`sd-nav-item ${tab === 'terminal' ? 'active' : ''}`} onClick={() => { setTab('terminal'); closeOnMobile() }} title="Kayıtlar">
            <span>📄</span>
            {sidebarOpen && <span>Kayıtlar</span>}
          </button>
          <button className={`sd-nav-item ${tab === 'search' ? 'active' : ''}`} onClick={() => { setTab('search'); setShowTodos(false); closeOnMobile() }} title="Arama">
            <span>🔍</span>
            {sidebarOpen && <span>Arama</span>}
          </button>
          <button className={`sd-nav-item ${tab === 'projects' ? 'active' : ''}`} onClick={() => { setTab('projects'); setShowTodos(false); closeOnMobile() }} title="Projeler">
            <span>📁</span>
            {sidebarOpen && <span>Projeler</span>}
          </button>
          <button className={`sd-nav-item ${tab === 'memory' ? 'active' : ''}`} onClick={() => { setTab('memory'); setShowTodos(false); closeOnMobile() }} title="Hafıza">
            <span>🧠</span>
            {sidebarOpen && <span>Hafıza</span>}
          </button>
          <button className={`sd-nav-item ${showTodos ? 'active' : ''}`} onClick={() => setShowTodos(v => !v)} title="Görev Listesi">
            <span>📋</span>
            {sidebarOpen && <span>Görevler {todos.length > 0 && <span className="sd-badge sd-badge-neutral">{doneTodos}/{todos.length}</span>}</span>}
          </button>
        </div>

        {sidebarOpen && (
          <>
            <div className="sd-sidebar-label" style={{ paddingLeft: 20, marginTop: 12 }}>Geçmiş</div>
            <div className="sd-sidebar-history">
              {conversations.map(c => (
                <div key={c.id} className={`sd-history-item ${c.id === activeConvId && tab === 'chat' ? 'active' : ''}`}
                  onClick={() => { setActiveConvId(c.id); setTab('chat'); closeOnMobile() }}>
                  <span className="sd-history-title">{c.title}</span>
                  <button className="sd-history-del" onClick={e => deleteConv(e, c.id)} title="Sil">✕</button>
                </div>
              ))}
            </div>
          </>
        )}

        <div className="sd-sidebar-footer" style={{ marginTop: 'auto' }}>
          <button className="sd-nav-item" onClick={() => setShowSettings(true)} title="Ayarlar">
            <span>⚙️</span>
            {sidebarOpen && <span>Ayarlar</span>}
          </button>
          {sidebarOpen && (
            <div className="sd-profile-pill">
              <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', color: 'var(--ink-dim)', fontSize: 10, fontFamily: 'var(--font-sans)' }}>
                {authUser.name}
              </span>
              <button className="sd-btn sd-btn-ghost" onClick={logout} style={{ fontSize: 9, padding: '2px 6px', borderRadius: 3, cursor: 'pointer' }}>
                Çıkış
              </button>
            </div>
          )}
        </div>
      </aside>

      {sidebarOpen && <div className="sd-backdrop" onClick={() => setSidebarOpen(false)} />}

      <main className="sd-main">
      {reconnecting && (
        <div className="sd-status-banner sd-status-banner warn show">Bağlantı kesildi, yeniden bağlanılıyor</div>
      )}
      {!connected && !reconnecting && (
        <div className="sd-status-banner sd-status-banner error show">Sunucuya bağlantı yok</div>
      )}
        <header className="sd-topbar">
          <div className="sd-topbar-left">
            <button className="sd-btn sd-btn-ghost" onClick={() => setSidebarOpen(v => !v)} style={{ padding: '5px 10px' }}>☰</button>
            <span className="sd-topbar-title">{tab === 'chat' ? '⌘ ALES' : '📄 Kayıtlar'}</span>
          </div>
          <div className="sd-topbar-right">
            {todos.length > 0 && (
              <button className="sd-btn sd-btn-ghost" onClick={() => setShowTodos(v => !v)} style={{ fontSize: 10, padding: '4px 10px' }}>
                📋 {doneTodos}/{todos.length} görev
              </button>
            )}
            {thinking && (
              <button className="sd-btn sd-btn-danger" onClick={cancelAgent} style={{ fontSize: 10, padding: '4px 10px', marginRight: 8 }}>⏹ Durdur</button>
            )}
            <div className="sd-status-indicator">
              <span className="sd-status-dot" style={{ background: connected ? 'var(--sage)' : 'var(--red)' }} />
              <span style={{ fontFamily: 'var(--font-sans)', fontSize: 10 }}>{connected ? 'Bağlı' : 'Çevrimdışı'}</span>
            </div>
            <button className="sd-btn sd-btn-secondary" onClick={() => setShowSettings(true)} style={{ padding: '5px 12px', fontSize: 11 }}>Ayarlar</button>
          </div>
        </header>

        <div className="sd-workspace">
          <div className="sd-content-scroll">
            {tab === 'chat' && (
              <div className="sd-chat-container">
                {messages.length === 0 && !thinking && (
                  <div className="sd-chat-empty">
                    <div className="sd-login-mark" style={{ width: 56, height: 56, fontSize: 24, marginBottom: 12 }}>A</div>
                    <div className="sd-chat-title">{getGreeting()}, Ali</div>
                    <div className="sd-chat-sub">
                      Bugün ne yapmak istersin? Aşağıdan bir kısayol seçebilir ya da aşağıya bir şeyler yazabilirsin.
                    </div>
                    <div className="suggestion-grid">
                      {SHORTCUTS.map((s) => (
                        <button
                          key={s.id}
                          className="suggestion-card sd-suggestion-card"
                          onClick={() => sendMessage(s.message)}
                          title={s.hint}
                        >
                          <div style={{ fontWeight: 700, fontFamily: 'var(--font-serif)' }}>{s.label}</div>
                          <div style={{ fontSize: '11px', color: 'var(--text-dim)', marginTop: 2 }}>{s.hint}</div>
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {messages.map((m, i) => (
                  <div key={i} style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                    {m.role === 'assistant' && m.steps?.length > 0 && <ConsoleStepList steps={m.steps} />}
                    <div className={`sd-msg-row ${m.role}`}>
                      {m.role === 'user'
                        ? <div className="sd-msg-bubble-user">{m.content}</div>
                        : (
                          <div className="sd-msg-assistant">
                            <div className="sd-assistant-avatar">A</div>
                            <div className="sd-msg-assistant-body" dangerouslySetInnerHTML={{ __html: renderMarkdown(m.content) }} />
                          </div>
                        )
                      }
                    </div>
                  </div>
                ))}

                {liveSteps.length > 0 && <ConsoleStepList steps={liveSteps} />}

                {thinking && (
                  <div className="sd-msg-row assistant">
                    <div className="sd-thinking-pill">
                      <span className="sd-pulse-dot" />
                      <span style={{ fontFamily: 'var(--font-sans)', fontSize: 11, fontWeight: 700 }}>Ajan çalışıyor...</span>
                    </div>
                  </div>
                )}
                <div ref={bottomRef} />
              </div>
            )}

            {tab === 'terminal' && (
              <div className="sd-panel-container">
                <div className="sd-panel-header">
                  <div className="sd-panel-title">Kayıtlar</div>
                  <button className="sd-btn sd-btn-ghost" onClick={() => setAgentLog([])} style={{ fontSize: 10, padding: '4px 8px' }}>Temizle</button>
                </div>
                <div className="sd-terminal-log">
                  {agentLog.length === 0 && (
                    <div style={{ color: 'var(--ink-dim)', padding: 32, textAlign: 'center', fontFamily: 'var(--font-sans)', fontSize: 11 }}>Henüz aktivite yok.</div>
                  )}
                  {agentLog.map((entry, i) => {
                    const t = new Date(entry.time).toLocaleTimeString('tr-TR', { hour: '2-digit', minute: '2-digit', second: '2-digit' })
                    if (entry.type === 'thinking') return <div key={i} className="sd-terminal-line" style={{ color: 'var(--amber)' }}><span className="sd-terminal-time">{t}</span><span className="sd-terminal-tag">thinking</span>{entry.text}</div>
                    if (entry.type === 'tool') return <div key={i} className="sd-terminal-line" style={{ color: 'var(--accent)' }}><span className="sd-terminal-time">{t}</span><span className="sd-terminal-tag">tool_call</span><b>{entry.name}</b>({JSON.stringify(entry.args || {}).substring(0, 160)})</div>
                    if (entry.type === 'result') return <div key={i} className="sd-terminal-line" style={{ color: 'var(--sage)' }}><span className="sd-terminal-time">{t}</span><span className="sd-terminal-tag">observation</span>[{entry.name}] {entry.text?.substring(0, 500)}</div>
                    if (entry.type === 'denied') return <div key={i} className="sd-terminal-line" style={{ color: 'var(--red)' }}><span className="sd-terminal-time">{t}</span><span className="sd-terminal-tag">denied</span>{entry.command}</div>
                    if (entry.type === 'status') return <div key={i} className="sd-terminal-line" style={{ color: 'var(--amber)' }}><span className="sd-terminal-time">{t}</span><span className="sd-terminal-tag">status</span>{entry.text}</div>
                    if (entry.type === 'response') return <div key={i} className="sd-terminal-line" style={{ color: 'var(--sage)' }}><span className="sd-terminal-time">{t}</span><span className="sd-terminal-tag">success</span>{entry.text}</div>
                    if (entry.type === 'user') return <div key={i} className="sd-terminal-line" style={{ color: 'var(--ink-soft)' }}><span className="sd-terminal-time">{t}</span><span className="sd-terminal-tag">user</span>{entry.text?.substring(0, 200)}</div>
                    return null
                  })}
                  <div ref={bottomRef} />
                </div>
              </div>
            )}

            {tab === 'search' && (
              <div className="sd-panel-container">
                <div className="sd-panel-header">
                  <div className="sd-panel-title">Arama</div>
                </div>
                <div style={{ padding: 10 }}>
                  <div className="form-group">
                    <label className="form-label">Sohbetlerde ara</label>
                    <input
                      className="input"
                      placeholder="İçerik veya başlıkta ara..."
                      value={searchTerm}
                      onChange={e => { setSearchTerm(e.target.value); runSearch(e.target.value) }}
                    />
                  </div>
                  {searchResults.length === 0 && searchTerm.trim() !== '' && (
                    <div style={{ color: 'var(--text-dim)', fontFamily: 'var(--font-sans)', fontSize: 11, padding: 10 }}>Eşleşen sohbet bulunamadı.</div>
                  )}
                  <div style={{ marginTop: 8 }}>
                    {searchResults.map(c => (
                      <div key={c.id} className="sd-history-item" onClick={() => loadConversation(c.id)}>
                        <span className="sd-history-title">{c.title}</span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            )}

            {tab === 'projects' && (
              <div className="sd-panel-container">
                <div className="sd-panel-header"><div className="sd-panel-title">Projeler</div></div>
                <div style={{ padding: 32, textAlign: 'center', color: 'var(--text-dim)', fontFamily: 'var(--font-sans)', fontSize: 11 }}>
                  Projeler ekranı Aşama 6'da yapılacak.
                </div>
              </div>
            )}

            {tab === 'memory' && (
              <div className="sd-panel-container">
                <div className="sd-panel-header"><div className="sd-panel-title">Hafıza</div></div>
                <div style={{ padding: 32, textAlign: 'center', color: 'var(--text-dim)', fontFamily: 'var(--font-sans)', fontSize: 11 }}>
                  Hafıza ekranı Aşama 5'te yapılacak.
                </div>
              </div>
            )}

            {showTodos && (
              <TodoSidebar todos={todos} doneTodos={doneTodos} onClose={() => setShowTodos(false)} />
            )}
          </div>

          {tab === 'chat' && (
            <div className="sd-composer-wrap">
              <div className="sd-composer-box">
                <textarea
                  className="sd-composer-input"
                  value={input}
                  onChange={e => setInput(e.target.value)}
                  onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendMessage() } }}
                  placeholder={connected ? "ALES'e bir kodlama görevi verin... (Enter = gönder, Shift+Enter = yeni satır)" : 'Bağlanıyor...'}
                  disabled={!connected}
                  rows={1}
                  style={{ resize: 'none', minHeight: 40, maxHeight: 120, overflowY: 'auto' }}
                />
                <button className="sd-btn sd-btn-primary" onClick={() => sendMessage()}
                  disabled={!connected || !input.trim()} style={{ padding: '8px 16px', alignSelf: 'flex-end' }}>↑</button>
              </div>
              <div className="sd-composer-hint">
                8 araç aktif · {connected ? '🟢 Bağlı' : '🔴 Çevrimdışı'} · Shift+Enter yeni satır
              </div>
            </div>
          )}
        </div>
      </main>
    </div>
  )
}