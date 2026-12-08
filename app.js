/* ============================================================================
   Dip Hunter PWA — Client Screener Engine, Sparklines & Stock Alert Integration
   ============================================================================ */
(() => {
  'use strict';

  const DEFAULT_APPS_SCRIPT_URL =
    'https://script.google.com/macros/s/AKfycbw5CrcOHgDFpMjR7-FsMJMRx6P0lRa9BbMARBksWn2JaL9hpnR4DS073JLx8iCQ18BN9g/exec';
  const DEFAULT_ALERT_APP_URL = 'https://prawitkeng-cmyk.github.io/stock-alert-pwa/';
  const SETTINGS_KEY = 'dip_hunter_settings_v1';

  const CATEGORY_ORDER = ['us_stocks', 'thai_stocks', 'foreign_etfs', 'thai_funds'];
  const CATEGORY_LABELS = {
    us_stocks: { flag: '🇺🇸', th: 'หุ้นนอก', en: 'US Stocks' },
    thai_stocks: { flag: '🇹🇭', th: 'หุ้นไทย', en: 'Thai Stocks (SET100)' },
    foreign_etfs: { flag: '🌍', th: 'กองทุนนอก', en: 'Foreign ETFs' },
    thai_funds: { flag: '🏛️', th: 'กองทุนไทย', en: 'Thai Mutual Funds' }
  };

  const DEFAULT_FILTERS = {
    min1Y: 50,
    minDip: 10,
    maxDip: 20,
    aboveEmaOnly: false,
    rsiZoneOnly: false,
    macdTriggerOnly: false,
    autoRelax: true,
    showAllPool: false,
    search: '',
    sort: 'score_desc'
  };

  const state = {
    data: null,
    activeCategory: 'us_stocks',
    viewMode: window.innerWidth >= 1024 ? 'cards' : 'cards',
    filters: { ...DEFAULT_FILTERS },
    settings: loadSettings(),
    selectedItem: null,
    alertItem: null,
    deferredInstallPrompt: null,
    sparkSeq: 0
  };

  // =========================================================================
  // SETTINGS & THEME
  // =========================================================================

  function loadSettings() {
    try {
      const saved = JSON.parse(localStorage.getItem(SETTINGS_KEY) || '{}');
      return {
        theme: saved.theme || 'dark',
        appsScriptUrl: saved.appsScriptUrl || DEFAULT_APPS_SCRIPT_URL,
        alertAppUrl: saved.alertAppUrl || DEFAULT_ALERT_APP_URL
      };
    } catch {
      return {
        theme: 'dark',
        appsScriptUrl: DEFAULT_APPS_SCRIPT_URL,
        alertAppUrl: DEFAULT_ALERT_APP_URL
      };
    }
  }

  function saveSettings() {
    try {
      localStorage.setItem(SETTINGS_KEY, JSON.stringify(state.settings));
    } catch {
      // ignore storage quota errors
    }
  }

  function applyTheme(theme) {
    const valid = ['dark', 'navy', 'emerald', 'light'].includes(theme) ? theme : 'dark';
    state.settings.theme = valid;
    document.documentElement.setAttribute('data-theme', valid);
    const metaTheme = document.querySelector('meta[name="theme-color"]');
    if (metaTheme) {
      const map = { dark: '#0f172a', navy: '#0c1933', emerald: '#0c1f1b', light: '#f3f6fb' };
      metaTheme.setAttribute('content', map[valid] || '#0f172a');
    }
    document.querySelectorAll('#themeGrid .theme-swatch').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.themePick === valid);
    });
  }

  // =========================================================================
  // UTILITIES & FORMATTERS
  // =========================================================================

  function escapeHtml(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function currencySymbol(cur) {
    return cur === 'THB' ? '฿' : '$';
  }

  function fmtPrice(val, decimals = 2) {
    const num = Number(val);
    if (!Number.isFinite(num)) return '-';
    return num.toLocaleString('en-US', {
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals
    });
  }

  function fmtSignedPct(val, decimals = 1) {
    const num = Number(val);
    if (!Number.isFinite(num)) return '-';
    const sign = num > 0 ? '+' : '';
    return `${sign}${num.toFixed(decimals)}%`;
  }

  function scoreTierClass(score) {
    if (score >= 80) return 'tier-high';
    if (score >= 62) return 'tier-good';
    if (score >= 45) return 'tier-mid';
    return 'tier-low';
  }

  function scoreColorClass(score) {
    if (score >= 80) return 'val-emerald';
    if (score >= 62) return 'val-sky';
    if (score >= 45) return 'val-amber';
    return 'val-rose';
  }

  function fmtMacdVal(val) {
    const num = Number(val);
    if (!Number.isFinite(num)) return '-';
    const abs = Math.abs(num);
    const dec = abs > 0 && abs < 0.1 ? 4 : abs < 10 ? 3 : 2;
    const sign = num > 0 ? '+' : '';
    return `${sign}${num.toFixed(dec)}`;
  }

  function macdStatusRank(status) {
    switch (status) {
      case 'bullish_cross': return 4;
      case 'bullish_above': return 3;
      case 'turning_up': return 2;
      default: return 1;
    }
  }

  function getGateInfo(item) {
    const gate1 = typeof item.gate1_trend === 'boolean' ? item.gate1_trend : Boolean(item.above_ema200);
    const rsi = Number(item.rsi_14);
    const gate2 = typeof item.gate2_pullback === 'boolean'
      ? item.gate2_pullback
      : (Number.isFinite(rsi) && rsi >= 30 && rsi <= 50);
    const macdStatus = item.macd_status || (item.macd_above_signal ? 'bullish_above' : 'bearish');
    const gate3 = typeof item.gate3_trigger === 'boolean'
      ? item.gate3_trigger
      : (macdStatus === 'bullish_cross' || macdStatus === 'bullish_above');
    const gatesPassed = (gate1 ? 1 : 0) + (gate2 ? 1 : 0) + (gate3 ? 1 : 0);
    const crossDays = item.macd_cross_days_ago ?? null;

    let macdShort = '⏳ ③ รอตัด';
    let macdFull = '⏳ รอตัดขึ้น';
    let macdPillCls = 'wait';
    if (macdStatus === 'bullish_cross') {
      const dayTag = crossDays === 0 ? 'วันนี้' : crossDays != null ? `${crossDays}d` : '';
      macdShort = dayTag ? `🔥 ③ ลั่นไก (${dayTag})` : '🔥 ③ ลั่นไก!';
      macdFull = dayTag ? `🔥 ลั่นไก (ตัดขึ้น ${dayTag})` : '🔥 ลั่นไก (ตัดขึ้น)';
      macdPillCls = 'fire';
    } else if (macdStatus === 'bullish_above') {
      macdShort = '✓ ③ MACD ขึ้น';
      macdFull = '✓ MACD > Signal';
      macdPillCls = 'pass';
    } else if (macdStatus === 'turning_up') {
      macdShort = '↗ ③ จ่อตัด';
      macdFull = '↗ จ่อตัดขึ้น';
      macdPillCls = 'warn';
    }

    return {
      gate1,
      gate2,
      gate3,
      gatesPassed,
      all3: gatesPassed === 3,
      macdStatus,
      macdShort,
      macdFull,
      macdPillCls,
      crossDays
    };
  }

  function renderMacdPill(item) {
    const g = getGateInfo(item);
    return `<span class="macd-pill ${escapeHtml(g.macdStatus)}">${escapeHtml(g.macdFull)}</span>`;
  }

  function renderGatesStrip(item) {
    const g = getGateInfo(item);
    const rsi = Number(item.rsi_14);
    const g1Cls = g.gate1 ? 'pass' : 'fail';
    const g1Txt = g.gate1 ? '✓ ① EMA200' : '✕ ① ใต้ EMA';

    const g2Cls = g.gate2 ? 'pass' : 'warn';
    const g2Txt = g.gate2
      ? '✓ ② RSI โซน'
      : (Number.isFinite(rsi) && rsi < 30 ? '⚡ ② Oversold' : `• ② RSI ${Number.isFinite(rsi) ? rsi.toFixed(0) : '-'}`);

    return `
      <div class="gates-strip" title="สูตร 3 ด่าน: ① ดูทาง EMA200 • ② รอย่อ RSI 30–50 • ③ ลั่นไก MACD (12,26,9)">
        <span class="gate-pill ${g1Cls}">${g1Txt}</span>
        <span class="gate-pill ${g2Cls}">${g2Txt}</span>
        <span class="gate-pill ${g.macdPillCls}">${escapeHtml(g.macdShort)}</span>
      </div>
    `;
  }

  function tradingViewUrl(item) {
    const sym = encodeURIComponent(item.tradingview_symbol || item.ticker);
    return `https://www.tradingview.com/chart/?symbol=${sym}`;
  }

  function showToast(message, type = 'info') {
    const container = document.getElementById('toastContainer');
    if (!container) return;
    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    toast.textContent = message;
    container.appendChild(toast);
    setTimeout(() => {
      toast.style.opacity = '0';
      toast.style.transition = 'opacity 0.25s ease';
      setTimeout(() => toast.remove(), 260);
    }, 3000);
  }

  async function copyText(text, successMsg) {
    try {
      await navigator.clipboard.writeText(text);
      showToast(successMsg || 'คัดลอกเรียบร้อยแล้ว', 'success');
    } catch {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
      showToast(successMsg || 'คัดลอกเรียบร้อยแล้ว', 'success');
    }
  }

  // =========================================================================
  // DATA LOADING
  // =========================================================================

  async function loadScreenerData(forceReload = false) {
    const labelEl = document.getElementById('lastUpdatedLabel');
    if (labelEl && forceReload) {
      labelEl.textContent = 'กำลังรีเฟรชข้อมูล...';
    }

    try {
      let payload = null;
      const isLocalFile = Boolean(window.__LOCAL_STANDALONE__) && location.protocol === 'file:';
      if (window.__EMBEDDED_SCREENER_DATA__ && (!forceReload || isLocalFile)) {
        payload = window.__EMBEDDED_SCREENER_DATA__;
      } else {
        const cacheBust = forceReload ? `?t=${Date.now()}` : '';
        const res = await fetch(`./data/screener_results.json${cacheBust}`, {
          cache: forceReload ? 'no-store' : 'no-cache'
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        payload = await res.json();
      }

      if (!payload || !payload.categories) {
        throw new Error('Invalid screener_results.json schema');
      }

      state.data = payload;
      updateHeaderMeta();
      updateCategoryTabBadges();
      renderCurrentView();
      if (forceReload) {
        if (isLocalFile) {
          showToast('รีเฟรชข้อมูลในไฟล์ Local แล้ว (หากมีไฟล์ข้อมูลใหม่ กดปุ่ม "นำเข้า JSON")', 'info');
        } else {
          showToast('อัปเดตผลสแกนล่าสุดเรียบร้อย', 'success');
        }
      }
    } catch (err) {
      if (window.__EMBEDDED_SCREENER_DATA__) {
        state.data = window.__EMBEDDED_SCREENER_DATA__;
        updateHeaderMeta();
        updateCategoryTabBadges();
        renderCurrentView();
        if (forceReload) {
          showToast('ใช้ข้อมูลที่ฝังอยู่ในไฟล์ Local แล้ว', 'info');
        }
        return;
      }
      console.error('Failed to load screener_results.json:', err);
      if (labelEl) labelEl.textContent = 'ไม่สามารถโหลดไฟล์ data/screener_results.json ได้';
      showToast('โหลดข้อมูลไม่สำเร็จ ตรวจสอบไฟล์ data/screener_results.json', 'error');
    }
  }

  function updateHeaderMeta() {
    if (!state.data) return;
    const isSample = state.data.mode === 'sample';
    const isLocal = Boolean(window.__LOCAL_STANDALONE__);
    const modeChip = document.getElementById('dataModeChip');
    const dot = document.getElementById('statusDot');
    const label = document.getElementById('lastUpdatedLabel');

    if (modeChip) {
      modeChip.textContent = isSample
        ? (isLocal ? 'Sample • Local' : 'Sample Preview')
        : (isLocal ? 'Local Offline' : 'Live Scan');
      modeChip.classList.toggle('sample', isSample);
    }
    if (dot) {
      dot.classList.toggle('sample', isSample);
    }
    if (label) {
      label.textContent = `อัปเดต ${state.data.generated_at_ict || state.data.generated_at || '-'}`;
    }

    // Strict count across all 4 categories
    let totalStrict = 0;
    const parts = [];
    CATEGORY_ORDER.forEach((key) => {
      const cat = state.data.categories[key];
      const sc = Number(cat?.strict_count || 0);
      totalStrict += sc;
      if (sc > 0) parts.push(`${CATEGORY_LABELS[key].th} ${sc}`);
    });
    const kpiStrict = document.getElementById('kpiStrictTotal');
    const kpiStrictSub = document.getElementById('kpiStrictSub');
    if (kpiStrict) kpiStrict.textContent = String(totalStrict);
    if (kpiStrictSub) {
      kpiStrictSub.textContent = parts.length
        ? parts.join(' • ')
        : '1Y > +50% • ย่อ -10% ถึง -20%';
    }
  }

  function updateCategoryTabBadges() {
    if (!state.data) return;
    CATEGORY_ORDER.forEach((key) => {
      const cat = state.data.categories[key];
      const countEl = document.getElementById(`count-${key}`);
      const tabEl = document.getElementById(`tab-${key}`);
      if (!cat || !tabEl) return;
      const top10Count = (cat.items || []).filter((i) => i.is_top10).length || Math.min(10, (cat.items || []).length);
      if (countEl) countEl.textContent = String(top10Count);

      const existingDot = tabEl.querySelector('.cat-relax-dot');
      if (cat.relaxed_applied && !existingDot) {
        const dot = document.createElement('span');
        dot.className = 'cat-relax-dot';
        dot.title = 'ใช้ Relaxed Filter เติมครบ 10 ตัว';
        tabEl.appendChild(dot);
      } else if (!cat.relaxed_applied && existingDot) {
        existingDot.remove();
      }
    });
  }

  // =========================================================================
  // REAL-TIME CLIENT FILTERING & RANKING ENGINE
  // =========================================================================

  function isDefaultFilters() {
    const f = state.filters;
    return (
      f.min1Y === DEFAULT_FILTERS.min1Y &&
      f.minDip === DEFAULT_FILTERS.minDip &&
      f.maxDip === DEFAULT_FILTERS.maxDip &&
      f.aboveEmaOnly === DEFAULT_FILTERS.aboveEmaOnly &&
      f.rsiZoneOnly === DEFAULT_FILTERS.rsiZoneOnly &&
      f.macdTriggerOnly === DEFAULT_FILTERS.macdTriggerOnly &&
      f.autoRelax === DEFAULT_FILTERS.autoRelax &&
      f.showAllPool === DEFAULT_FILTERS.showAllPool &&
      f.search.trim() === ''
    );
  }

  function computeFilteredItems() {
    const cat = state.data?.categories?.[state.activeCategory];
    if (!cat || !Array.isArray(cat.items)) {
      return { items: [], relaxedNote: '', strictMatches: 0, totalPool: 0 };
    }

    const f = state.filters;
    const pool = cat.items;
    const q = f.search.trim().toLowerCase();

    // Fast path: untouched default filters -> show exact official Top 10 from scanner
    if (isDefaultFilters()) {
      const top10 = pool.filter((item) => item.is_top10);
      const base = top10.length ? top10.map((x) => ({ ...x })) : pool.slice(0, 10).map((x) => ({ ...x }));
      return {
        items: sortItems(base, f.sort, true),
        relaxedNote: cat.relaxation_note || '',
        strictMatches: base.filter((x) => x.match_tier === 'strict').length,
        totalPool: pool.length
      };
    }

    // Apply search + optional technical 3-gate constraints first
    const basePool = pool.filter((item) => {
      if (q) {
        const hay = `${item.ticker} ${item.display_ticker} ${item.name} ${item.sector}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      const g = getGateInfo(item);
      if (f.aboveEmaOnly && !g.gate1) return false;
      if (f.rsiZoneOnly && !g.gate2) return false;
      if (f.macdTriggerOnly && !g.gate3) return false;
      return true;
    });

    const minDipVal = Math.min(f.minDip, f.maxDip);
    const maxDipVal = Math.max(f.minDip, f.maxDip);
    const pbUpper = -minDipVal; // e.g. -10
    const pbLower = -maxDipVal; // e.g. -20

    const passesCriteria = (item, minRet, lowerPb, upperPb) => {
      const retOk =
        minRet <= 0
          ? item.effective_1y_pct >= minRet
          : item.effective_1y_pct >= minRet && item.return_1y_pct > 0;
      return retOk && item.pullback_pct >= lowerPb && item.pullback_pct <= upperPb;
    };

    const matchedStrict = [];
    const used = new Set();

    basePool.forEach((item) => {
      if (passesCriteria(item, f.min1Y, pbLower, pbUpper)) {
        const isPrimaryStrict =
          item.effective_1y_pct >= 50 &&
          item.return_1y_pct > 0 &&
          item.pullback_pct >= -20 &&
          item.pullback_pct <= -10;
        matchedStrict.push({
          ...item,
          match_tier: isPrimaryStrict ? 'strict' : 'near_miss',
          match_label: isPrimaryStrict ? 'Strict Match' : 'Custom Match',
          short_tag: `1Y ≥ +${f.min1Y}%`
        });
        used.add(item.ticker);
      }
    });

    matchedStrict.sort((a, b) => b.dip_score - a.dip_score);

    let result = [...matchedStrict];
    let relaxedNote = '';

    // Progressive relaxation if Auto-Relax is ON, not searching, and < 10 matched
    const targetCount = f.showAllPool ? basePool.length : 10;
    if (f.autoRelax && !q && result.length < targetCount) {
      const steps = [
        { minRet: Math.max(20, Math.round(f.min1Y * 0.6)), lo: pbLower - 5, hi: Math.min(0, pbUpper + 3), tag: `1Y > +${Math.max(20, Math.round(f.min1Y * 0.6))}%` },
        { minRet: 15, lo: pbLower - 8, hi: Math.min(0, pbUpper + 5), tag: '1Y > +15%' },
        { minRet: 5, lo: -35, hi: -2, tag: '1Y > +5%' },
        { minRet: -999, lo: -95, hi: 0, tag: 'Top Dip Score' }
      ];

      let deepestTag = '';
      for (const st of steps) {
        if (result.length >= targetCount) break;
        const extras = basePool
          .filter((item) => !used.has(item.ticker) && passesCriteria(item, st.minRet, st.lo, st.hi))
          .sort((a, b) => b.dip_score - a.dip_score);

        for (const ex of extras) {
          if (result.length >= targetCount) break;
          result.push({
            ...ex,
            match_tier: 'relaxed',
            match_label: 'Relaxed Filter',
            short_tag: st.tag
          });
          used.add(ex.ticker);
          deepestTag = st.tag;
        }
      }

      if (deepestTag) {
        relaxedNote = `พบ ${matchedStrict.length} ตัวตรงตามเกณฑ์ที่ปรับไว้ (1Y ≥ +${f.min1Y}%, ย่อ -${minDipVal}% ถึง -${maxDipVal}%) จึงเปิด Relaxed Filter (${deepestTag}) เติมให้ครบ ${result.length} ตัว โดยเรียงตัวที่ผ่านเกณฑ์ไว้ด้านบนสุด`;
      }
    }

    if (!f.showAllPool) {
      result = result.slice(0, 10);
    }

    return {
      items: sortItems(result, f.sort, f.sort === 'score_desc'),
      relaxedNote,
      strictMatches: matchedStrict.length,
      totalPool: pool.length
    };
  }

  function sortItems(items, sortMode, keepTierPriority = true) {
    const tierRank = { strict: 0, near_miss: 1, relaxed: 2, candidate: 3 };
    return [...items].sort((a, b) => {
      if (keepTierPriority && sortMode === 'score_desc') {
        const tr = (tierRank[a.match_tier] ?? 9) - (tierRank[b.match_tier] ?? 9);
        if (tr !== 0) return tr;
      }
      switch (sortMode) {
        case 'gates_desc': {
          const ga = getGateInfo(a);
          const gb = getGateInfo(b);
          return (
            (gb.all3 ? 1 : 0) - (ga.all3 ? 1 : 0) ||
            macdStatusRank(gb.macdStatus) - macdStatusRank(ga.macdStatus) ||
            gb.gatesPassed - ga.gatesPassed ||
            b.dip_score - a.dip_score
          );
        }
        case 'return_desc':
          return b.return_1y_pct - a.return_1y_pct;
        case 'pullback_asc':
          return a.pullback_pct - b.pullback_pct; // deeper pullback first
        case 'rsi_asc':
          return a.rsi_14 - b.rsi_14;
        case 'change_desc':
          return b.change_1d_pct - a.change_1d_pct;
        case 'score_desc':
        default:
          return b.dip_score - a.dip_score || b.effective_1y_pct - a.effective_1y_pct;
      }
    });
  }

  // =========================================================================
  // SVG MINI SPARKLINE & DETAIL INTERACTIVE CHART
  // =========================================================================

  function renderMiniSparkline(item, width = 116, height = 42) {
    const vals = Array.isArray(item.sparkline_60d) ? item.sparkline_60d : [];
    if (vals.length < 2) {
      return `<span class="spark-caption">ไม่มีข้อมูลกราฟ</span>`;
    }
    const padX = 5;
    const padY = 6;
    const min = Math.min(...vals);
    const max = Math.max(...vals);
    const span = max - min || 1;

    const coords = vals.map((v, i) => {
      const x = padX + (i / (vals.length - 1)) * (width - padX * 2);
      const y = height - padY - ((v - min) / span) * (height - padY * 2);
      return [x, y];
    });

    const linePts = coords.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ');
    const areaPts = `${padX},${height - padY} ${linePts} ${(width - padX).toFixed(1)},${height - padY}`;

    const peakIdx = Math.min(vals.length - 1, Math.max(0, Number(item.sparkline_high_idx ?? 0)));
    const [pkX, pkY] = coords[peakIdx];
    const [endX, endY] = coords[coords.length - 1];

    // Optional EMA 200 horizontal guide if within chart vertical range
    let emaLine = '';
    const ema = Number(item.ema_200);
    if (Number.isFinite(ema) && ema >= min && ema <= max) {
      const emaY = height - padY - ((ema - min) / span) * (height - padY * 2);
      emaLine = `<line x1="${padX}" y1="${emaY.toFixed(1)}" x2="${width - padX}" y2="${emaY.toFixed(1)}" stroke="#38bdf8" stroke-width="1" stroke-dasharray="3 3" opacity="0.55" />`;
    }

    const gradId = `spkGrad_${++state.sparkSeq}`;
    const strokeColor = item.above_ema200 ? '#34d399' : '#fb923c';

    return `
      <svg class="spark-svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" aria-hidden="true">
        <defs>
          <linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="${strokeColor}" stop-opacity="0.28" />
            <stop offset="100%" stop-color="${strokeColor}" stop-opacity="0.01" />
          </linearGradient>
        </defs>
        ${emaLine}
        <polygon points="${areaPts}" fill="url(#${gradId})" />
        <polyline fill="none" stroke="${strokeColor}" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" points="${linePts}" />
        <circle cx="${pkX.toFixed(1)}" cy="${pkY.toFixed(1)}" r="2.6" fill="#34d399" />
        <circle cx="${endX.toFixed(1)}" cy="${endY.toFixed(1)}" r="3.2" fill="#f97316" stroke="#090d16" stroke-width="1.2" />
      </svg>
    `;
  }

  function renderDetailChart(item) {
    const vals = Array.isArray(item.sparkline_60d) ? item.sparkline_60d : [];
    const dates = Array.isArray(item.sparkline_dates) ? item.sparkline_dates : [];
    if (vals.length < 2) {
      return '<p class="panel-sub">ไม่มีข้อมูลกราฟ 60 วัน</p>';
    }

    const w = 440;
    const h = 168;
    const padL = 8;
    const padR = 8;
    const padT = 16;
    const padB = 20;

    const ema = Number(item.ema_200);
    const high60 = Number(item.high_60d);
    const includeEma = Number.isFinite(ema) && ema >= Math.min(...vals) * 0.9 && ema <= Math.max(...vals) * 1.1;

    const minVal = Math.min(...vals, includeEma ? ema : Infinity);
    const maxVal = Math.max(...vals, Number.isFinite(high60) ? high60 : -Infinity);
    const span = maxVal - minVal || 1;

    const mapX = (i) => padL + (i / (vals.length - 1)) * (w - padL - padR);
    const mapY = (v) => h - padB - ((v - minVal) / span) * (h - padT - padB);

    const coords = vals.map((v, i) => [mapX(i), mapY(v)]);
    const linePts = coords.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ');
    const areaPts = `${padL},${h - padB} ${linePts} ${(w - padR).toFixed(1)},${h - padB}`;

    const peakIdx = Math.min(vals.length - 1, Math.max(0, Number(item.sparkline_high_idx ?? 0)));
    const [pkX, pkY] = coords[peakIdx];
    const [endX, endY] = coords[coords.length - 1];

    const highY = mapY(high60);
    const emaLineHtml = includeEma
      ? `<line x1="${padL}" y1="${mapY(ema).toFixed(1)}" x2="${w - padR}" y2="${mapY(ema).toFixed(1)}" stroke="#38bdf8" stroke-width="1.2" stroke-dasharray="5 4" opacity="0.8" />
         <text x="${padL + 4}" y="${(mapY(ema) - 4).toFixed(1)}" fill="#38bdf8" font-size="9.5" font-family="JetBrains Mono, monospace">EMA200 ${fmtPrice(ema, item.decimals)}</text>`
      : '';

    const firstDate = dates[0] || '';
    const lastDate = dates[dates.length - 1] || '';

    // Optional MACD (12, 26, 9) sub-chart synced 1:1 with the 60D price chart
    const macdArr = Array.isArray(item.macd_60d) ? item.macd_60d : [];
    const sigArr = Array.isArray(item.macd_signal_60d) ? item.macd_signal_60d : [];
    const histArr = Array.isArray(item.macd_hist_60d) ? item.macd_hist_60d : [];
    let macdSubHtml = '';

    if (macdArr.length === vals.length && sigArr.length === vals.length && histArr.length === vals.length) {
      const mh = 104;
      const mPadT = 10;
      const mPadB = 10;
      const allM = [...macdArr, ...sigArr, ...histArr, 0];
      const mMin = Math.min(...allM);
      const mMax = Math.max(...allM);
      const mSpan = mMax - mMin || 1;
      const mapMY = (v) => mh - mPadB - ((v - mMin) / mSpan) * (mh - mPadT - mPadB);
      const zeroY = mapMY(0);

      const barW = Math.max(2.5, Math.min(7.5, ((w - padL - padR) / vals.length) * 0.62));
      const histBars = histArr
        .map((hv, i) => {
          const cx = mapX(i);
          const yVal = mapMY(hv);
          const yTop = Math.min(zeroY, yVal);
          const barH = Math.max(1, Math.abs(yVal - zeroY));
          const prevHv = i > 0 ? histArr[i - 1] : hv;
          const color = hv >= 0
            ? (hv >= prevHv ? '#10b981' : '#34d399')
            : (hv > prevHv ? '#fb7185' : '#f43f5e');
          const opacity = hv >= 0
            ? (hv >= prevHv ? '0.88' : '0.48')
            : (hv > prevHv ? '0.48' : '0.85');
          return `<rect x="${(cx - barW / 2).toFixed(1)}" y="${yTop.toFixed(1)}" width="${barW.toFixed(1)}" height="${barH.toFixed(1)}" rx="1" fill="${color}" opacity="${opacity}" />`;
        })
        .join('');

      const macdPts = macdArr.map((v, i) => `${mapX(i).toFixed(1)},${mapMY(v).toFixed(1)}`).join(' ');
      const sigPts = sigArr.map((v, i) => `${mapX(i).toFixed(1)},${mapMY(v).toFixed(1)}`).join(' ');

      // Highlight latest bullish crossover inside the 60D window if present
      let crossMarker = '';
      for (let i = histArr.length - 1; i >= 1; i--) {
        if (histArr[i] > 0 && histArr[i - 1] <= 0) {
          const cx = mapX(i);
          const cy = mapMY(macdArr[i]);
          crossMarker = `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="5" fill="none" stroke="#34d399" stroke-width="1.8" />`;
          break;
        }
      }

      const g = getGateInfo(item);
      macdSubHtml = `
        <div class="macd-subchart-wrap">
          <div class="chart-header-row" style="margin-bottom:0.35rem;">
            <span style="color:var(--text-muted); font-weight:600;">ด่าน 3 • MACD (12, 26, 9)</span>
            <span id="detailMacdReadout" class="chart-hover-readout mono">${escapeHtml(g.macdFull)}</span>
          </div>
          <svg id="detailMacdSvg" class="detail-macd-svg" viewBox="0 0 ${w} ${mh}" preserveAspectRatio="none">
            <line x1="${padL}" y1="${zeroY.toFixed(1)}" x2="${w - padR}" y2="${zeroY.toFixed(1)}" stroke="#64748b" stroke-width="1" stroke-dasharray="3 3" opacity="0.55" />
            ${histBars}
            <polyline fill="none" stroke="#f97316" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" points="${sigPts}" />
            <polyline fill="none" stroke="#38bdf8" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" points="${macdPts}" />
            ${crossMarker}
            <line id="macdCrosshair" x1="0" y1="${mPadT}" x2="0" y2="${mh - mPadB}" stroke="#94a3b8" stroke-width="1" stroke-dasharray="3 3" opacity="0" />
            <circle id="macdHoverDot" cx="0" cy="0" r="3.8" fill="#38bdf8" stroke="#090d16" stroke-width="1.4" opacity="0" />
          </svg>
          <div class="chart-legend">
            <span class="legend-item"><span class="legend-dot" style="background:#38bdf8;"></span>MACD</span>
            <span class="legend-item"><span class="legend-dot" style="background:#f97316;"></span>Signal</span>
            <span class="legend-item"><span class="legend-dot" style="background:#10b981;"></span>Hist (+)</span>
            <span class="legend-item"><span class="legend-dot" style="background:#f43f5e;"></span>Hist (-)</span>
          </div>
        </div>
      `;
    }

    return `
      <div class="chart-container">
        <div class="chart-header-row">
          <span style="color:var(--text-muted); font-weight:600;">กราฟราคา 60 วัน + EMA 200</span>
          <span id="detailChartReadout" class="chart-hover-readout mono">แตะหรือเลื่อนบนกราฟเพื่อดูค่า</span>
        </div>
        <svg id="detailChartSvg" class="detail-chart-svg" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">
          <defs>
            <linearGradient id="detailAreaGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="#34d399" stop-opacity="0.28" />
              <stop offset="100%" stop-color="#34d399" stop-opacity="0.01" />
            </linearGradient>
          </defs>
          <line x1="${padL}" y1="${highY.toFixed(1)}" x2="${w - padR}" y2="${highY.toFixed(1)}" stroke="#10b981" stroke-width="1" stroke-dasharray="4 4" opacity="0.65" />
          <text x="${w - padR - 4}" y="${Math.max(11, highY - 4).toFixed(1)}" text-anchor="end" fill="#34d399" font-size="9.5" font-family="JetBrains Mono, monospace">60D High ${fmtPrice(high60, item.decimals)}</text>
          ${emaLineHtml}
          <polygon points="${areaPts}" fill="url(#detailAreaGrad)" />
          <polyline fill="none" stroke="#34d399" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" points="${linePts}" />
          <circle cx="${pkX.toFixed(1)}" cy="${pkY.toFixed(1)}" r="4" fill="#34d399" />
          <circle cx="${endX.toFixed(1)}" cy="${endY.toFixed(1)}" r="4.5" fill="#f97316" stroke="#090d16" stroke-width="1.5" />
          <line id="chartCrosshair" x1="0" y1="${padT}" x2="0" y2="${h - padB}" stroke="#94a3b8" stroke-width="1" stroke-dasharray="3 3" opacity="0" />
          <circle id="chartHoverDot" cx="0" cy="0" r="4.5" fill="#38bdf8" stroke="#090d16" stroke-width="1.5" opacity="0" />
          <text x="${padL}" y="${h - 4}" fill="#94a3b8" font-size="9.5" font-family="JetBrains Mono, monospace">${escapeHtml(firstDate)}</text>
          <text x="${w - padR}" y="${h - 4}" text-anchor="end" fill="#94a3b8" font-size="9.5" font-family="JetBrains Mono, monospace">${escapeHtml(lastDate)}</text>
        </svg>
        ${macdSubHtml}
      </div>
    `;
  }

  function bindDetailChartScrub(item) {
    const svg = document.getElementById('detailChartSvg');
    const readout = document.getElementById('detailChartReadout');
    const crosshair = document.getElementById('chartCrosshair');
    const hoverDot = document.getElementById('chartHoverDot');
    if (!svg || !readout || !crosshair || !hoverDot) return;

    const macdSvg = document.getElementById('detailMacdSvg');
    const macdReadout = document.getElementById('detailMacdReadout');
    const macdCrosshair = document.getElementById('macdCrosshair');
    const macdHoverDot = document.getElementById('macdHoverDot');

    const vals = item.sparkline_60d || [];
    const dates = item.sparkline_dates || [];
    const macdArr = Array.isArray(item.macd_60d) ? item.macd_60d : [];
    const sigArr = Array.isArray(item.macd_signal_60d) ? item.macd_signal_60d : [];
    const histArr = Array.isArray(item.macd_hist_60d) ? item.macd_hist_60d : [];
    const hasMacd = Boolean(macdSvg && macdArr.length === vals.length && sigArr.length === vals.length && histArr.length === vals.length);
    if (vals.length < 2) return;

    const w = 440;
    const h = 168;
    const padL = 8;
    const padR = 8;
    const padT = 16;
    const padB = 20;
    const ema = Number(item.ema_200);
    const high60 = Number(item.high_60d);
    const includeEma = Number.isFinite(ema) && ema >= Math.min(...vals) * 0.9 && ema <= Math.max(...vals) * 1.1;
    const minVal = Math.min(...vals, includeEma ? ema : Infinity);
    const maxVal = Math.max(...vals, Number.isFinite(high60) ? high60 : -Infinity);
    const span = maxVal - minVal || 1;
    const curSym = currencySymbol(item.currency);

    let mMin = 0;
    let mSpan = 1;
    const mh = 104;
    const mPadT = 10;
    const mPadB = 10;
    if (hasMacd) {
      const allM = [...macdArr, ...sigArr, ...histArr, 0];
      mMin = Math.min(...allM);
      mSpan = Math.max(...allM) - mMin || 1;
    }

    const defaultMacdLabel = getGateInfo(item).macdFull;

    const handleMove = (clientX, sourceSvg) => {
      const rect = sourceSvg.getBoundingClientRect();
      const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
      const idx = Math.round(ratio * (vals.length - 1));
      const val = vals[idx];
      const dtLabel = dates[idx] || `Day ${idx + 1}`;
      const offHigh = high60 > 0 ? ((val - high60) / high60) * 100 : 0;

      const x = padL + (idx / (vals.length - 1)) * (w - padL - padR);
      const y = h - padB - ((val - minVal) / span) * (h - padT - padB);

      crosshair.setAttribute('x1', x.toFixed(1));
      crosshair.setAttribute('x2', x.toFixed(1));
      crosshair.setAttribute('opacity', '0.85');
      hoverDot.setAttribute('cx', x.toFixed(1));
      hoverDot.setAttribute('cy', y.toFixed(1));
      hoverDot.setAttribute('opacity', '1');

      readout.textContent = `${dtLabel} • ${curSym}${fmtPrice(val, item.decimals)} (${offHigh.toFixed(1)}% จาก High)`;

      if (hasMacd && macdCrosshair && macdHoverDot && macdReadout) {
        const mv = macdArr[idx];
        const sv = sigArr[idx];
        const hv = histArr[idx];
        const my = mh - mPadB - ((mv - mMin) / mSpan) * (mh - mPadT - mPadB);
        macdCrosshair.setAttribute('x1', x.toFixed(1));
        macdCrosshair.setAttribute('x2', x.toFixed(1));
        macdCrosshair.setAttribute('opacity', '0.85');
        macdHoverDot.setAttribute('cx', x.toFixed(1));
        macdHoverDot.setAttribute('cy', my.toFixed(1));
        macdHoverDot.setAttribute('opacity', '1');
        macdReadout.textContent = `M ${fmtMacdVal(mv)} / S ${fmtMacdVal(sv)} / H ${fmtMacdVal(hv)}`;
      }
    };

    const handleLeave = () => {
      crosshair.setAttribute('opacity', '0');
      hoverDot.setAttribute('opacity', '0');
      readout.textContent = 'แตะหรือเลื่อนบนกราฟเพื่อดูค่า';
      if (hasMacd && macdCrosshair && macdHoverDot && macdReadout) {
        macdCrosshair.setAttribute('opacity', '0');
        macdHoverDot.setAttribute('opacity', '0');
        macdReadout.textContent = defaultMacdLabel;
      }
    };

    [svg, macdSvg].filter(Boolean).forEach((el) => {
      el.addEventListener('pointermove', (e) => handleMove(e.clientX, el));
      el.addEventListener('pointerdown', (e) => handleMove(e.clientX, el));
      el.addEventListener('pointerleave', handleLeave);
    });
  }

  function renderGatesVerdict(item) {
    const g = getGateInfo(item);
    const curSym = currencySymbol(item.currency);
    const rsi = Number(item.rsi_14);

    const g1Icon = g.gate1 ? '✓' : '✕';
    const g1Cls = g.gate1 ? 'pass' : 'fail';
    const g1Desc = g.gate1
      ? `ราคาปิด ${curSym}${fmtPrice(item.price, item.decimals)} ยืนเหนือ EMA ${item.ema_period || 200} (${fmtSignedPct(item.dist_ema200_pct, 1)}) — เทรนด์ใหญ่ขาขึ้น`
      : `ราคาอยู่ใต้ EMA ${item.ema_period || 200} (${fmtSignedPct(item.dist_ema200_pct, 1)}) — เคล็ดลับ: เทรนด์ใหญ่ยังไม่ยืนเหนือเส้น ควรระวังหรือข้ามก่อน`;

    const g2Icon = g.gate2 ? '✓' : '!';
    const g2Cls = g.gate2 ? 'pass' : 'warn';
    const g2Desc = g.gate2
      ? `RSI(14) อยู่ที่ ${rsi.toFixed(1)} ในโซนพักตัวสวย (30–50) ไม่ตึงเกินไป เหมาะรอยืนยันเข้าสะสม`
      : rsi < 30
        ? `RSI(14) อยู่ที่ ${rsi.toFixed(1)} (Oversold ลึก < 30) — แรงขายยังหนัก ควรรอแท่งเทียน/MACD กลับตัวชัดๆ`
        : `RSI(14) อยู่ที่ ${rsi.toFixed(1)} (> 50) — ราคาเริ่มดีดตัวขึ้นแล้ว เช็กความคุ้มค่าก่อนไล่ราคา`;

    let g3Icon = '⏳';
    let g3Cls = 'wait';
    let g3Desc = 'MACD ยังชี้ลงใต้เส้น Signal — เคล็ดลับ: ใจร่มๆ รอเส้น MACD ตัดขึ้นก่อน กันเด้งหลอก';
    if (g.macdStatus === 'bullish_cross') {
      g3Icon = '🔥';
      g3Cls = 'pass';
      const dayTxt = g.crossDays === 0 ? 'เพิ่งตัดขึ้นวันนี้' : `ตัดขึ้นเมื่อ ${g.crossDays} วันก่อน`;
      g3Desc = `MACD (${fmtMacdVal(item.macd_line)}) ตัดขึ้นเหนือ Signal (${fmtMacdVal(item.macd_signal)}) ${dayTxt} พร้อม Histogram กลับเป็นบวก — จังหวะไฟเขียวเข้าซื้อ!`;
    } else if (g.macdStatus === 'bullish_above') {
      g3Icon = '✓';
      g3Cls = 'pass';
      g3Desc = `MACD (${fmtMacdVal(item.macd_line)}) ยืนเหนือ Signal (${fmtMacdVal(item.macd_signal)}) แล้ว (Hist ${fmtMacdVal(item.macd_hist)}) — โมเมนตัมฝั่งซื้อคุมเกม`;
    } else if (g.macdStatus === 'turning_up') {
      g3Icon = '↗';
      g3Cls = 'warn';
      g3Desc = `MACD (${fmtMacdVal(item.macd_line)}) กำลังงัดหัวขึ้นเข้าใกล้ Signal (${fmtMacdVal(item.macd_signal)}) แรงขายเริ่มแผ่ว — เฝ้าจับตาใกล้จุดลั่นไก`;
    }

    const summaryBadge = g.all3
      ? `<span class="all-gates-tag">🎯 ครบ 3 ด่าน</span>`
      : `<span class="macd-pill ${escapeHtml(g.macdStatus)}">ผ่าน ${g.gatesPassed} / 3 ด่าน</span>`;

    return `
      <div class="gates-verdict-box">
        <div class="gates-verdict-head">
          <strong style="font-size:0.84rem;">เช็กลิสต์สูตร 3 ด่าน (ดูทาง • รอย่อ • ลั่นไก)</strong>
          ${summaryBadge}
        </div>
        <div class="gate-check-list">
          <div class="gate-check-row">
            <span class="gate-check-badge ${g1Cls}">${g1Icon}</span>
            <div class="gate-check-content">
              <div class="gate-check-title">ด่าน 1 • ดูทาง (EMA 200)</div>
              <div class="gate-check-desc">${g1Desc}</div>
            </div>
          </div>
          <div class="gate-check-row">
            <span class="gate-check-badge ${g2Cls}">${g2Icon}</span>
            <div class="gate-check-content">
              <div class="gate-check-title">ด่าน 2 • รอย่อ (RSI 14 โซน 30–50)</div>
              <div class="gate-check-desc">${g2Desc}</div>
            </div>
          </div>
          <div class="gate-check-row">
            <span class="gate-check-badge ${g3Cls}">${g3Icon}</span>
            <div class="gate-check-content">
              <div class="gate-check-title">ด่าน 3 • ลั่นไก (MACD 12, 26, 9)</div>
              <div class="gate-check-desc">${g3Desc}</div>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  // =========================================================================
  // RENDERING CARDS, TABLE & KPIs
  // =========================================================================

  function renderMatchBadge(item) {
    const tier = item.match_tier || 'candidate';
    const label = item.match_label || 'Candidate';
    const tag = tier === 'relaxed' && item.short_tag ? ` · ${item.short_tag}` : '';
    const dot = tier === 'strict' ? '●' : tier === 'near_miss' ? '◆' : '⚡';
    return `<span class="match-badge ${escapeHtml(tier)}">${dot} ${escapeHtml(label + tag)}</span>`;
  }

  function renderCard(item, idx) {
    const curSym = currencySymbol(item.currency);
    const chgCls = item.change_1d_pct >= 0 ? 'up' : 'down';
    const emaCls = item.above_ema200 ? 'above' : 'below';
    const emaArrow = item.above_ema200 ? '▲' : '▼';
    const scoreBarCls = scoreTierClass(item.dip_score);
    const scoreTxtCls = scoreColorClass(item.dip_score);
    const showRallySub = item.rally_1y_pct > item.return_1y_pct + 5;
    const g = getGateInfo(item);

    const chartBtnHtml =
      item.category === 'thai_funds' && item.finnomena_url
        ? `<a href="${escapeHtml(item.finnomena_url)}" target="_blank" rel="noopener noreferrer" class="btn" data-stop-card="1" title="ดูข้อมูลกองทุนบน Finnomena">
             <span>📊 ดูข้อมูล Finnomena</span>
           </a>`
        : `<a href="${escapeHtml(tradingViewUrl(item))}" target="_blank" rel="noopener noreferrer" class="btn" data-stop-card="1" title="เปิดกราฟบน TradingView">
             <span>📈 ดูกราฟ TradingView</span>
           </a>`;

    return `
      <article class="asset-card ${g.all3 ? 'gates-all-pass' : ''}" data-ticker="${escapeHtml(item.ticker)}">
        <div class="card-clickable" data-action="open-detail" data-ticker="${escapeHtml(item.ticker)}">
          <!-- Header -->
          <div class="card-head">
            <div class="card-identity">
              <div class="rank-badge mono ${idx < 3 ? 'top3' : ''}">#${idx + 1}</div>
              <div class="ticker-block">
                <div class="ticker-row">
                  <span class="ticker-symbol mono">${escapeHtml(item.display_ticker || item.ticker)}</span>
                  <span class="sector-tag">${escapeHtml(item.sector)}</span>
                </div>
                <div class="asset-name" title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</div>
              </div>
            </div>
            ${renderMatchBadge(item)}
          </div>

          <!-- Price + 60D Sparkline -->
          <div class="price-spark-row" style="margin-top:0.7rem;">
            <div class="price-col">
              <div class="price-main mono">
                <span class="price-cur">${escapeHtml(curSym)}</span>${fmtPrice(item.price, item.decimals)}
              </div>
              <div class="price-change-row">
                <span class="chg-pill mono ${chgCls}">${fmtSignedPct(item.change_1d_pct, 2)}</span>
                <span class="price-date mono">${escapeHtml(item.last_date || '')}</span>
              </div>
            </div>
            <div class="spark-col">
              ${renderMiniSparkline(item, 118, 42)}
              <span class="spark-caption">กราฟ 60 วัน • จุดส้ม=ล่าสุด</span>
            </div>
          </div>

          <!-- Core 3-Column Metrics Strip -->
          <div class="metrics-strip" style="margin-top:0.75rem;">
            <div class="metric-cell">
              <span class="metric-label">1Y Return</span>
              <span class="metric-value mono ${item.return_1y_pct >= 0 ? 'val-emerald' : 'val-rose'}">${fmtSignedPct(item.return_1y_pct, 1)}</span>
              <span class="metric-sub mono">${showRallySub ? `Low→Peak ${fmtSignedPct(item.rally_1y_pct, 0)}` : `52W Low ${curSym}${fmtPrice(item.low_52w, item.decimals)}`}</span>
            </div>

            <div class="metric-cell">
              <span class="metric-label">Pullback 1–2M</span>
              <span class="metric-value mono val-orange">${fmtSignedPct(item.pullback_pct, 1)}</span>
              <span class="metric-sub mono">High ${curSym}${fmtPrice(item.high_60d, item.decimals)}</span>
            </div>

            <div class="metric-cell">
              <span class="metric-label">RSI(14) &amp; EMA200</span>
              <span class="metric-value mono">${Number(item.rsi_14).toFixed(1)}</span>
              <span class="ema-pill mono ${emaCls}">${emaArrow} ${fmtSignedPct(item.dist_ema200_pct, 1)} EMA</span>
            </div>
          </div>

          <!-- 3-Gate Signal Strip (EMA200 + RSI + MACD) -->
          <div style="margin-top:0.65rem;">
            ${renderGatesStrip(item)}
          </div>

          <!-- Dip Score Bar -->
          <div class="score-section" style="margin-top:0.68rem;">
            <div class="score-header">
              <span class="score-title">
                <span>Dip Score</span>
                ${g.all3 ? '<span class="all-gates-tag">🎯 ครบ 3 ด่าน</span>' : ''}
              </span>
              <span class="score-num mono ${scoreTxtCls}">${item.dip_score}<span class="score-denom"> / 100</span></span>
            </div>
            <div class="score-track">
              <div class="score-fill ${scoreBarCls}" style="width: ${Math.max(4, Math.min(100, item.dip_score))}%"></div>
            </div>
          </div>
        </div>

        <!-- Action Buttons -->
        <div class="card-actions">
          ${chartBtnHtml}
          <button type="button" class="btn btn-primary" data-action="open-alert" data-ticker="${escapeHtml(item.ticker)}">
            <span>🔔 เพิ่มเข้าแจ้งเตือน</span>
          </button>
        </div>
      </article>
    `;
  }

  function renderTableRow(item, idx) {
    const curSym = currencySymbol(item.currency);
    const chgCls = item.change_1d_pct >= 0 ? 'up' : 'down';
    const emaCls = item.above_ema200 ? 'above' : 'below';
    const emaArrow = item.above_ema200 ? '▲' : '▼';
    const scoreBarCls = scoreTierClass(item.dip_score);
    const scoreTxtCls = scoreColorClass(item.dip_score);
    const g = getGateInfo(item);

    const chartHref = item.category === 'thai_funds' && item.finnomena_url ? item.finnomena_url : tradingViewUrl(item);
    const chartTitle = item.category === 'thai_funds' ? 'ดูข้อมูล Finnomena' : 'ดูกราฟ TradingView';

    return `
      <tr>
        <td class="mono" style="color:var(--text-muted); font-weight:600;">#${idx + 1}</td>
        <td class="card-clickable" data-action="open-detail" data-ticker="${escapeHtml(item.ticker)}">
          <div style="display:flex; align-items:center; gap:0.45rem; flex-wrap:wrap;">
            <strong class="mono">${escapeHtml(item.display_ticker || item.ticker)}</strong>
            ${renderMatchBadge(item)}
            ${g.all3 ? '<span class="all-gates-tag">🎯 3/3</span>' : ''}
          </div>
          <div class="asset-name" style="max-width:240px;" title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</div>
        </td>
        <td class="td-right mono">
          <div style="font-weight:700;">${escapeHtml(curSym)}${fmtPrice(item.price, item.decimals)}</div>
          <span class="chg-pill ${chgCls}" style="font-size:0.7rem;">${fmtSignedPct(item.change_1d_pct, 2)}</span>
        </td>
        <td class="td-right mono">
          <div class="${item.return_1y_pct >= 0 ? 'val-emerald' : 'val-rose'}" style="font-weight:700;">${fmtSignedPct(item.return_1y_pct, 1)}</div>
          ${item.rally_1y_pct > item.return_1y_pct + 5 ? `<div class="metric-sub">Peak ${fmtSignedPct(item.rally_1y_pct, 0)}</div>` : ''}
        </td>
        <td class="td-right mono">
          <div class="val-orange" style="font-weight:700;">${fmtSignedPct(item.pullback_pct, 1)}</div>
          <div class="metric-sub">Hi ${escapeHtml(curSym)}${fmtPrice(item.high_60d, item.decimals)}</div>
        </td>
        <td class="td-center card-clickable" data-action="open-detail" data-ticker="${escapeHtml(item.ticker)}">
          ${renderMiniSparkline(item, 94, 34)}
        </td>
        <td class="td-center mono">
          <div style="font-weight:600;">RSI ${Number(item.rsi_14).toFixed(1)}</div>
          <div class="ema-pill ${emaCls}" style="justify-content:center;">${emaArrow} ${fmtSignedPct(item.dist_ema200_pct, 1)}</div>
        </td>
        <td class="td-center card-clickable" data-action="open-detail" data-ticker="${escapeHtml(item.ticker)}">
          <div>${renderMacdPill(item)}</div>
          <div class="metric-sub mono" style="margin-top:0.18rem;">H ${fmtMacdVal(item.macd_hist)}</div>
        </td>
        <td class="table-score-cell">
          <div style="display:flex; justify-content:space-between; font-size:0.78rem; margin-bottom:0.22rem;">
            <strong class="mono ${scoreTxtCls}">${item.dip_score}</strong>
            <span class="score-denom">/100</span>
          </div>
          <div class="score-track">
            <div class="score-fill ${scoreBarCls}" style="width:${Math.max(4, Math.min(100, item.dip_score))}%"></div>
          </div>
        </td>
        <td class="td-center table-actions-cell">
          <div style="display:inline-flex; gap:0.35rem;">
            <a href="${escapeHtml(chartHref)}" target="_blank" rel="noopener noreferrer" class="btn btn-sm" title="${escapeHtml(chartTitle)}">📈</a>
            <button type="button" class="btn btn-primary btn-sm" data-action="open-alert" data-ticker="${escapeHtml(item.ticker)}" title="เพิ่มเข้าแจ้งเตือน">🔔</button>
          </div>
        </td>
      </tr>
    `;
  }

  function renderCurrentView() {
    if (!state.data) return;
    const cat = state.data.categories[state.activeCategory];
    const { items, relaxedNote } = computeFilteredItems();

    // Update KPI tiles for current displayed view (3-Gate Summary)
    const avgScore = items.length ? Math.round(items.reduce((s, x) => s + x.dip_score, 0) / items.length) : 0;
    const gatesArr = items.map((x) => getGateInfo(x));
    const aboveEma = gatesArr.filter((g) => g.gate1).length;
    const rsiOk = gatesArr.filter((g) => g.gate2).length;
    const macdOk = gatesArr.filter((g) => g.gate3).length;
    const all3Count = gatesArr.filter((g) => g.all3).length;

    const avgEl = document.getElementById('kpiAvgScore');
    if (avgEl) avgEl.textContent = items.length ? `${avgScore}/100` : '-';
    document.getElementById('kpiAboveEma').textContent = items.length ? `${aboveEma} / ${items.length}` : '-';
    document.getElementById('kpiRsiZone').textContent = items.length ? `${rsiOk} / ${items.length}` : '-';
    const kpiMacdEl = document.getElementById('kpiMacdTrigger');
    const kpiMacdSubEl = document.getElementById('kpiMacdSub');
    if (kpiMacdEl) kpiMacdEl.textContent = items.length ? `${macdOk} / ${items.length}` : '-';
    if (kpiMacdSubEl) {
      kpiMacdSubEl.textContent = items.length
        ? `ตัดขึ้น / เหนือ Signal • ครบ 3 ด่าน ${all3Count} ตัว`
        : 'ตัดขึ้น / เหนือ Signal • ครบ 3 ด่าน -';
    }

    // Relaxed Filter / Near Miss Banner
    const noticeBanner = document.getElementById('relaxNoticeBanner');
    const noticeText = document.getElementById('relaxNoticeText');
    if (relaxedNote) {
      const hasRelaxed = items.some((x) => x.match_tier === 'relaxed');
      const prefix = hasRelaxed ? 'Relaxed Filter Active:' : 'Near Miss Top-Up:';
      noticeBanner.classList.remove('hidden');
      noticeText.innerHTML = `<strong>${prefix}</strong> ${escapeHtml(relaxedNote)}`;
    } else {
      noticeBanner.classList.add('hidden');
    }

    // Results summary bar
    const catMeta = CATEGORY_LABELS[state.activeCategory];
    document.getElementById('resultsSummaryText').innerHTML =
      `${catMeta.flag} <strong>${catMeta.th}</strong> — แสดง <strong>${items.length}</strong> รายการ` +
      (state.filters.showAllPool ? ' (ทั้งหมดใน Pool)' : ' (Top 10)');
    document.getElementById('scannedCountText').textContent =
      `สแกนทั้งหมด ${cat?.total_scanned || 0} ตัว • Strict ${cat?.strict_count || 0}`;

    // Reset button visibility
    document.getElementById('btnResetFilters').classList.toggle('hidden', isDefaultFilters());

    // Empty vs Cards vs Table
    const cardsEl = document.getElementById('cardsView');
    const tableWrapEl = document.getElementById('tableView');
    const tableBodyEl = document.getElementById('tableBody');
    const emptyEl = document.getElementById('emptyState');

    if (!items.length) {
      cardsEl.classList.add('hidden');
      tableWrapEl.classList.add('hidden');
      emptyEl.classList.remove('hidden');
      return;
    }

    emptyEl.classList.add('hidden');
    if (state.viewMode === 'table') {
      cardsEl.classList.add('hidden');
      tableWrapEl.classList.remove('hidden');
      tableBodyEl.innerHTML = items.map((item, idx) => renderTableRow(item, idx)).join('');
    } else {
      tableWrapEl.classList.add('hidden');
      cardsEl.classList.remove('hidden');
      cardsEl.innerHTML = items.map((item, idx) => renderCard(item, idx)).join('');
    }
  }

  // =========================================================================
  // DETAIL DRAWER & ALERT MODAL
  // =========================================================================

  function findItemByTicker(ticker) {
    const cat = state.data?.categories?.[state.activeCategory];
    if (!cat) return null;
    const hit = (cat.items || []).find((i) => i.ticker === ticker);
    if (hit) return hit;
    for (const key of CATEGORY_ORDER) {
      const found = (state.data.categories[key]?.items || []).find((i) => i.ticker === ticker);
      if (found) return found;
    }
    return null;
  }

  function openDetailDrawer(ticker) {
    const item = findItemByTicker(ticker);
    if (!item) return;
    state.selectedItem = item;

    const curSym = currencySymbol(item.currency);
    const titleEl = document.getElementById('drawerTitle');
    const badgeEl = document.getElementById('drawerBadge');
    const subEl = document.getElementById('drawerSub');
    const bodyEl = document.getElementById('drawerBody');
    const footerEl = document.getElementById('drawerFooter');

    titleEl.textContent = `${item.display_ticker || item.ticker} • ${curSym}${fmtPrice(item.price, item.decimals)}`;
    badgeEl.className = `match-badge ${item.match_tier || 'candidate'}`;
    badgeEl.textContent = item.match_label || 'Candidate';
    subEl.textContent = `${item.name} • ${item.sector}`;

    const bd = item.score_breakdown || { pullback: 0, ema200: 0, rsi: 0, macd: 0, momentum_1y: 0 };
    const hasMacdScore = typeof bd.macd === 'number';
    const breakdownRows = hasMacdScore
      ? [
          { label: 'จังหวะย่อตัว 1–2M (Pullback -10%..-20%)', val: bd.pullback, max: 25, cls: 'tier-good' },
          { label: 'ด่าน 1 • ดูทาง (ยืนเหนือ EMA 200)', val: bd.ema200, max: 20, cls: 'tier-high' },
          { label: 'ด่าน 2 • รอย่อ (RSI 14 โซน 30–50)', val: bd.rsi, max: 20, cls: 'tier-mid' },
          { label: 'ด่าน 3 • ลั่นไก (MACD 12, 26, 9)', val: bd.macd, max: 20, cls: 'tier-good' },
          { label: 'พลังเทรนด์ 1 ปี (1Y Uptrend)', val: bd.momentum_1y, max: 15, cls: 'tier-high' }
        ]
      : [
          { label: 'จังหวะย่อตัว 1–2M (Pullback -10%..-20%)', val: bd.pullback, max: 30, cls: 'tier-good' },
          { label: 'โครงสร้างขาขึ้นระยะยาว (EMA 200)', val: bd.ema200, max: 25, cls: 'tier-high' },
          { label: 'โมเมนตัม RSI(14) โซน 30–50', val: bd.rsi, max: 25, cls: 'tier-mid' },
          { label: 'พลังเทรนด์ 1 ปี (1Y Uptrend)', val: bd.momentum_1y, max: 20, cls: 'tier-high' }
        ];

    const g = getGateInfo(item);
    const stopLossVal = Number.isFinite(Number(item.suggested_stop_loss))
      ? item.suggested_stop_loss
      : Number((item.suggested_buy * 0.94).toFixed(item.decimals));
    const stopDistPct = item.price > 0 ? ((stopLossVal - item.price) / item.price) * 100 : 0;

    bodyEl.innerHTML = `
      ${renderDetailChart(item)}

      ${renderGatesVerdict(item)}

      <div>
        <div style="display:flex; justify-content:space-between; align-items:baseline; margin-bottom:0.5rem;">
          <strong style="font-size:0.86rem;">เจาะลึกคะแนน Dip Score</strong>
          <span class="mono ${scoreColorClass(item.dip_score)}" style="font-size:1.15rem; font-weight:700;">${item.dip_score} / 100</span>
        </div>
        <div class="breakdown-list">
          ${breakdownRows
            .map(
              (r) => `
            <div class="breakdown-item">
              <div class="breakdown-top">
                <span style="color:var(--text-secondary);">${r.label}</span>
                <span class="mono" style="font-weight:600;">${Number(r.val).toFixed(1)} / ${r.max}</span>
              </div>
              <div class="score-track">
                <div class="score-fill ${r.cls}" style="width:${Math.min(100, (r.val / r.max) * 100).toFixed(1)}%"></div>
              </div>
            </div>
          `
            )
            .join('')}
        </div>
      </div>

      <div>
        <strong style="font-size:0.86rem; display:block; margin-bottom:0.5rem;">ระดับราคาและแผนเทรดสำคัญ</strong>
        <div class="levels-grid">
          <div class="level-row">
            <div class="level-label">1Y Return / Low→Peak</div>
            <div class="level-val mono val-emerald">${fmtSignedPct(item.return_1y_pct, 1)} <span style="font-size:0.72rem; color:var(--text-muted);">(${fmtSignedPct(item.rally_1y_pct, 0)})</span></div>
          </div>
          <div class="level-row">
            <div class="level-label">ย่อตัว 60D / 30D</div>
            <div class="level-val mono val-orange">${fmtSignedPct(item.pullback_pct, 1)} <span style="font-size:0.72rem; color:var(--text-muted);">(${fmtSignedPct(item.pullback_30d_pct, 1)})</span></div>
          </div>
          <div class="level-row">
            <div class="level-label">High 60 วัน (${escapeHtml(item.high_60d_date || '-')})</div>
            <div class="level-val mono">${escapeHtml(curSym)}${fmtPrice(item.high_60d, item.decimals)}</div>
          </div>
          <div class="level-row">
            <div class="level-label">EMA ${item.ema_period || 200} (${fmtSignedPct(item.dist_ema200_pct, 1)})</div>
            <div class="level-val mono ${item.above_ema200 ? 'val-emerald' : 'val-rose'}">${escapeHtml(curSym)}${fmtPrice(item.ema_200, item.decimals)}</div>
          </div>
          <div class="level-row">
            <div class="level-label">RSI (14)</div>
            <div class="level-val mono">${Number(item.rsi_14).toFixed(1)} <span style="font-size:0.72rem; color:var(--text-muted);">${item.rsi_14 >= 30 && item.rsi_14 <= 50 ? 'โซนสวย' : item.rsi_14 < 30 ? 'Oversold' : 'ฟื้นตัว'}</span></div>
          </div>
          <div class="level-row">
            <div class="level-label">MACD / Signal (Hist)</div>
            <div class="level-val mono" style="font-size:0.8rem;">${fmtMacdVal(item.macd_line)} / ${fmtMacdVal(item.macd_signal)} <span style="font-size:0.7rem; color:${item.macd_hist >= 0 ? 'var(--emerald-bright)' : 'var(--rose-bright)'};">(${fmtMacdVal(item.macd_hist)})</span></div>
          </div>
          <div class="level-row">
            <div class="level-label">แนวรับแนะนำ (Buy Alert)</div>
            <div class="level-val mono val-emerald">${escapeHtml(curSym)}${fmtPrice(item.suggested_buy, item.decimals)}</div>
          </div>
          <div class="level-row">
            <div class="level-label">เป้ารีบาวด์ (Sell Alert)</div>
            <div class="level-val mono val-sky">${escapeHtml(curSym)}${fmtPrice(item.suggested_sell, item.decimals)}</div>
          </div>
          <div class="level-row">
            <div class="level-label">Stop Loss แนะนำ (${fmtSignedPct(stopDistPct, 1)})</div>
            <div class="level-val mono val-rose">${escapeHtml(curSym)}${fmtPrice(stopLossVal, item.decimals)}</div>
          </div>
          <div class="level-row">
            <div class="level-label">กรอบ 52 สัปดาห์</div>
            <div class="level-val mono" style="font-size:0.78rem;">${escapeHtml(curSym)}${fmtPrice(item.low_52w, item.decimals)} – ${fmtPrice(item.high_52w, item.decimals)}</div>
          </div>
        </div>
      </div>
    `;

    const extraFundBtn =
      item.category === 'thai_funds' && item.finnomena_url
        ? `<a href="${escapeHtml(item.finnomena_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-sm">📊 Finnomena</a>`
        : '';

    footerEl.innerHTML = `
      ${extraFundBtn}
      <a href="${escapeHtml(tradingViewUrl(item))}" target="_blank" rel="noopener noreferrer" class="btn btn-sm">
        📈 กราฟ TradingView${item.category === 'thai_funds' ? ` (${escapeHtml(item.tradingview_symbol)})` : ''}
      </a>
      <button type="button" id="drawerSendAlertBtn" class="btn btn-primary btn-sm" style="margin-left:auto;">
        🔔 เพิ่มเข้าแจ้งเตือน
      </button>
    `;

    document.getElementById('drawerSendAlertBtn').addEventListener('click', () => {
      closeOverlay('detailOverlay');
      openAlertModal(item.ticker);
    });

    bodyEl.scrollTop = 0;
    bindDetailChartScrub(item);
    openOverlay('detailOverlay');
  }

  function openAlertModal(ticker) {
    const item = findItemByTicker(ticker);
    if (!item) return;
    state.alertItem = item;

    const curSym = currencySymbol(item.currency);
    const g = getGateInfo(item);
    const stopLossVal = Number.isFinite(Number(item.suggested_stop_loss))
      ? item.suggested_stop_loss
      : Number((item.suggested_buy * 0.94).toFixed(item.decimals));

    document.getElementById('alertSymbolInput').value = item.alert_symbol || item.ticker;
    document.getElementById('alertTypeInput').value = item.alert_type || 'หุ้นนอก';
    document.getElementById('alertNameInput').value = item.name || item.ticker;
    document.getElementById('alertBuyInput').value = item.suggested_buy;
    document.getElementById('alertSellInput').value = item.suggested_sell;
    document.getElementById('alertBuyHint').textContent = `ราคาปัจจุบัน ${curSym}${fmtPrice(item.price, item.decimals)} • EMA200 ${curSym}${fmtPrice(item.ema_200, item.decimals)}`;
    document.getElementById('alertSellHint').textContent = `High 60D ${curSym}${fmtPrice(item.high_60d, item.decimals)} (Upside ${fmtSignedPct(((item.suggested_sell - item.price) / item.price) * 100, 1)})`;

    const slEl = document.getElementById('alertStopLossVal');
    const macdSumEl = document.getElementById('alertMacdSummary');
    if (slEl) {
      const slPct = item.price > 0 ? ((stopLossVal - item.price) / item.price) * 100 : 0;
      slEl.textContent = `${curSym}${fmtPrice(stopLossVal, item.decimals)} (${fmtSignedPct(slPct, 1)} จากราคาปัจจุบัน)`;
    }
    if (macdSumEl) {
      macdSumEl.textContent = `สูตร 3 ด่าน: ผ่าน ${g.gatesPassed}/3 • ด่าน 3 MACD: ${g.macdFull}`;
    }

    const statusBox = document.getElementById('alertSyncStatus');
    statusBox.className = 'sync-status-box hidden';
    statusBox.textContent = '';

    openOverlay('alertOverlay');
  }

  async function sendAlertToStockAlertPwa() {
    const item = state.alertItem;
    if (!item) return;
    const url = (state.settings.appsScriptUrl || '').trim();
    const statusBox = document.getElementById('alertSyncStatus');
    const sendBtn = document.getElementById('btnSendToSheet');

    if (!url) {
      statusBox.className = 'sync-status-box err';
      statusBox.textContent = 'ยังไม่ได้ตั้งค่า Google Apps Script URL — กดปุ่มตั้งค่ามุมขวาบนเพื่อระบุ URL';
      return;
    }

    const payload = {
      action: 'add',
      symbol: document.getElementById('alertSymbolInput').value.trim() || item.alert_symbol,
      type: document.getElementById('alertTypeInput').value.trim() || item.alert_type,
      name: document.getElementById('alertNameInput').value.trim() || item.name,
      manualPrice: Number(item.price),
      buyTarget: Number(document.getElementById('alertBuyInput').value || 0),
      sellTarget: Number(document.getElementById('alertSellInput').value || 0)
    };

    sendBtn.disabled = true;
    sendBtn.textContent = 'กำลังส่ง...';
    statusBox.className = 'sync-status-box';
    statusBox.textContent = 'กำลังเชื่อมต่อไปยัง Google Sheets (stock-alert-pwa)...';

    try {
      // Omit Content-Type: application/json to avoid CORS preflight with Google Apps Script
      const res = await fetch(url, {
        method: 'POST',
        body: JSON.stringify(payload)
      });
      const json = await res.json();
      if (json && json.status === 'success') {
        statusBox.className = 'sync-status-box ok';
        statusBox.innerHTML = `✅ เพิ่ม <strong>${escapeHtml(payload.symbol)}</strong> ลง Google Sheets เรียบร้อยแล้ว (ID: ${escapeHtml(json.id || 'OK')}) พร้อมแจ้งเตือน LINE OA!`;
        showToast(`เพิ่ม ${payload.symbol} เข้า Watchlist เรียบร้อย`, 'success');
      } else {
        throw new Error(json?.message || 'Apps Script ส่งค่าผิดพลาดกลับมา');
      }
    } catch (err) {
      statusBox.className = 'sync-status-box err';
      statusBox.textContent = `ไม่สามารถส่งตรงได้ (${err.message}) — คุณสามารถกด "คัดลอกแผนราคา" แล้ววางในเว็บ stock-alert-pwa ได้ทันที`;
      showToast('ส่งเข้า Google Sheet ไม่สำเร็จ', 'error');
    } finally {
      sendBtn.disabled = false;
      sendBtn.textContent = '🚀 ส่งเข้า Google Sheet / LINE';
    }
  }

  async function testAppsScriptConnection() {
    const url = document.getElementById('cfgAppsScriptUrl').value.trim();
    const box = document.getElementById('settingsTestResult');
    if (!url) {
      box.className = 'sync-status-box err';
      box.textContent = 'กรุณาระบุ Google Apps Script Web App URL';
      return;
    }
    box.className = 'sync-status-box';
    box.textContent = 'กำลังทดสอบเชื่อมต่อ Apps Script...';
    try {
      const res = await fetch(url);
      const json = await res.json();
      if (json && json.status === 'success') {
        box.className = 'sync-status-box ok';
        box.textContent = `✅ เชื่อมต่อสำเร็จ! Apps Script v${json.version || '2.x'} • Watchlist ${Array.isArray(json.data) ? json.data.length : 0} รายการ • LINE OA: ${json.lineConfigured ? 'พร้อมใช้งาน' : 'ยังไม่ตั้งค่า Token'}`;
      } else {
        throw new Error(json?.message || 'Unexpected response');
      }
    } catch (err) {
      box.className = 'sync-status-box err';
      box.textContent = `❌ เชื่อมต่อไม่สำเร็จ: ${err.message}`;
    }
  }

  function openOverlay(id) {
    const el = document.getElementById(id);
    if (el) el.classList.add('open');
  }

  function closeOverlay(id) {
    const el = document.getElementById(id);
    if (el) el.classList.remove('open');
  }

  // =========================================================================
  // EVENT WIRING
  // =========================================================================

  function syncFilterControlsUI() {
    const f = state.filters;
    document.getElementById('sliderMin1Y').value = String(f.min1Y);
    document.getElementById('valMin1Y').textContent = `+${f.min1Y}%`;

    document.getElementById('sliderMinDip').value = String(f.minDip);
    document.getElementById('valMinDip').textContent = `-${f.minDip}%`;

    document.getElementById('sliderMaxDip').value = String(f.maxDip);
    document.getElementById('valMaxDip').textContent = `-${f.maxDip}%`;

    document.getElementById('searchInput').value = f.search;
    document.getElementById('btnClearSearch').classList.toggle('hidden', !f.search);
    document.getElementById('sortSelect').value = f.sort;

    const chipAuto = document.getElementById('chipAutoRelax');
    chipAuto.classList.toggle('active-amber', f.autoRelax);
    chipAuto.setAttribute('aria-pressed', String(f.autoRelax));

    const all3Active = f.aboveEmaOnly && f.rsiZoneOnly && f.macdTriggerOnly;
    const chipAll3 = document.getElementById('chipAll3Gates');
    if (chipAll3) {
      chipAll3.classList.toggle('active-emerald', all3Active);
      chipAll3.setAttribute('aria-pressed', String(all3Active));
    }

    const chipEma = document.getElementById('chipAboveEma');
    chipEma.classList.toggle('active-emerald', f.aboveEmaOnly);
    chipEma.setAttribute('aria-pressed', String(f.aboveEmaOnly));

    const chipRsi = document.getElementById('chipRsiZone');
    chipRsi.classList.toggle('active', f.rsiZoneOnly);
    chipRsi.setAttribute('aria-pressed', String(f.rsiZoneOnly));

    const chipMacd = document.getElementById('chipMacdTrigger');
    if (chipMacd) {
      chipMacd.classList.toggle('active', f.macdTriggerOnly);
      chipMacd.setAttribute('aria-pressed', String(f.macdTriggerOnly));
    }

    const chipPool = document.getElementById('chipShowAllPool');
    chipPool.classList.toggle('active', f.showAllPool);
    chipPool.setAttribute('aria-pressed', String(f.showAllPool));
  }

  function resetFilters() {
    state.filters = { ...DEFAULT_FILTERS };
    syncFilterControlsUI();
    renderCurrentView();
  }

  function bindEvents() {
    // 4-Category Tabs
    document.getElementById('categoryTabs').addEventListener('click', (e) => {
      const btn = e.target.closest('.cat-tab');
      if (!btn || !btn.dataset.cat) return;
      state.activeCategory = btn.dataset.cat;
      document.querySelectorAll('#categoryTabs .cat-tab').forEach((tab) => {
        const isActive = tab.dataset.cat === state.activeCategory;
        tab.classList.toggle('active', isActive);
        tab.setAttribute('aria-selected', String(isActive));
      });
      renderCurrentView();
    });

    // Search
    const searchInput = document.getElementById('searchInput');
    searchInput.addEventListener('input', (e) => {
      state.filters.search = e.target.value;
      document.getElementById('btnClearSearch').classList.toggle('hidden', !state.filters.search);
      renderCurrentView();
    });

    document.getElementById('btnClearSearch').addEventListener('click', () => {
      state.filters.search = '';
      searchInput.value = '';
      document.getElementById('btnClearSearch').classList.add('hidden');
      renderCurrentView();
    });

    // Keyboard shortcut `/` or `Ctrl+K` for quick search, `Esc` to close modals
    document.addEventListener('keydown', (e) => {
      if ((e.key === '/' && document.activeElement.tagName !== 'INPUT') || ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k')) {
        e.preventDefault();
        searchInput.focus();
      } else if (e.key === 'Escape') {
        closeOverlay('detailOverlay');
        closeOverlay('alertOverlay');
        closeOverlay('settingsOverlay');
      }
    });

    // Sort & View Toggle
    document.getElementById('sortSelect').addEventListener('change', (e) => {
      state.filters.sort = e.target.value;
      renderCurrentView();
    });

    document.getElementById('btnViewCards').addEventListener('click', () => {
      state.viewMode = 'cards';
      document.getElementById('btnViewCards').classList.add('active');
      document.getElementById('btnViewTable').classList.remove('active');
      renderCurrentView();
    });

    document.getElementById('btnViewTable').addEventListener('click', () => {
      state.viewMode = 'table';
      document.getElementById('btnViewTable').classList.add('active');
      document.getElementById('btnViewCards').classList.remove('active');
      renderCurrentView();
    });

    // Mobile Filter Drawer Toggle
    const btnToggleMob = document.getElementById('btnToggleFiltersMobile');
    const slidersArea = document.getElementById('filterSlidersArea');
    btnToggleMob.addEventListener('click', () => {
      const open = slidersArea.classList.toggle('open');
      btnToggleMob.setAttribute('aria-expanded', String(open));
    });

    // Real-Time Sliders
    document.getElementById('sliderMin1Y').addEventListener('input', (e) => {
      state.filters.min1Y = Number(e.target.value);
      document.getElementById('valMin1Y').textContent = `+${state.filters.min1Y}%`;
      renderCurrentView();
    });

    document.getElementById('sliderMinDip').addEventListener('input', (e) => {
      const val = Number(e.target.value);
      state.filters.minDip = val;
      if (state.filters.maxDip < val) {
        state.filters.maxDip = Math.min(45, val + 5);
        document.getElementById('sliderMaxDip').value = String(state.filters.maxDip);
        document.getElementById('valMaxDip').textContent = `-${state.filters.maxDip}%`;
      }
      document.getElementById('valMinDip').textContent = `-${val}%`;
      renderCurrentView();
    });

    document.getElementById('sliderMaxDip').addEventListener('input', (e) => {
      const val = Number(e.target.value);
      state.filters.maxDip = val;
      if (state.filters.minDip > val) {
        state.filters.minDip = Math.max(0, val - 5);
        document.getElementById('sliderMinDip').value = String(state.filters.minDip);
        document.getElementById('valMinDip').textContent = `-${state.filters.minDip}%`;
      }
      document.getElementById('valMaxDip').textContent = `-${val}%`;
      renderCurrentView();
    });

    // Toggle Chips
    document.getElementById('chipAutoRelax').addEventListener('click', () => {
      state.filters.autoRelax = !state.filters.autoRelax;
      syncFilterControlsUI();
      renderCurrentView();
    });
    const chipAll3El = document.getElementById('chipAll3Gates');
    if (chipAll3El) {
      chipAll3El.addEventListener('click', () => {
        const turnOn = !(state.filters.aboveEmaOnly && state.filters.rsiZoneOnly && state.filters.macdTriggerOnly);
        state.filters.aboveEmaOnly = turnOn;
        state.filters.rsiZoneOnly = turnOn;
        state.filters.macdTriggerOnly = turnOn;
        syncFilterControlsUI();
        renderCurrentView();
      });
    }
    document.getElementById('chipAboveEma').addEventListener('click', () => {
      state.filters.aboveEmaOnly = !state.filters.aboveEmaOnly;
      syncFilterControlsUI();
      renderCurrentView();
    });
    document.getElementById('chipRsiZone').addEventListener('click', () => {
      state.filters.rsiZoneOnly = !state.filters.rsiZoneOnly;
      syncFilterControlsUI();
      renderCurrentView();
    });
    const chipMacdEl = document.getElementById('chipMacdTrigger');
    if (chipMacdEl) {
      chipMacdEl.addEventListener('click', () => {
        state.filters.macdTriggerOnly = !state.filters.macdTriggerOnly;
        syncFilterControlsUI();
        renderCurrentView();
      });
    }
    document.getElementById('chipShowAllPool').addEventListener('click', () => {
      state.filters.showAllPool = !state.filters.showAllPool;
      syncFilterControlsUI();
      renderCurrentView();
    });

    document.getElementById('btnResetFilters').addEventListener('click', resetFilters);
    document.getElementById('btnEmptyReset').addEventListener('click', resetFilters);
    document.getElementById('btnReloadData').addEventListener('click', () => loadScreenerData(true));

    // Delegated Card & Table Clicks
    const handleListClick = (e) => {
      if (e.target.closest('[data-stop-card="1"]')) return;
      const alertBtn = e.target.closest('[data-action="open-alert"]');
      if (alertBtn) {
        e.stopPropagation();
        openAlertModal(alertBtn.dataset.ticker);
        return;
      }
      const detailTrigger = e.target.closest('[data-action="open-detail"]');
      if (detailTrigger) {
        openDetailDrawer(detailTrigger.dataset.ticker);
      }
    };
    document.getElementById('cardsView').addEventListener('click', handleListClick);
    document.getElementById('tableBody').addEventListener('click', handleListClick);

    // Detail Drawer Close
    document.getElementById('btnCloseDrawer').addEventListener('click', () => closeOverlay('detailOverlay'));
    document.getElementById('detailOverlay').addEventListener('click', (e) => {
      if (e.target.id === 'detailOverlay') closeOverlay('detailOverlay');
    });

    // Alert Modal Actions
    document.getElementById('btnCloseAlertModal').addEventListener('click', () => closeOverlay('alertOverlay'));
    document.getElementById('alertOverlay').addEventListener('click', (e) => {
      if (e.target.id === 'alertOverlay') closeOverlay('alertOverlay');
    });
    document.getElementById('btnSendToSheet').addEventListener('click', sendAlertToStockAlertPwa);
    document.getElementById('btnCopyTicker').addEventListener('click', () => {
      const sym = document.getElementById('alertSymbolInput').value.trim();
      copyText(sym, `คัดลอก Ticker "${sym}" แล้ว`);
    });
    document.getElementById('btnCopyTradePlan').addEventListener('click', () => {
      const item = state.alertItem;
      if (!item) return;
      const sym = document.getElementById('alertSymbolInput').value.trim();
      const buy = document.getElementById('alertBuyInput').value;
      const sell = document.getElementById('alertSellInput').value;
      const curSym = currencySymbol(item.currency);
      const g = getGateInfo(item);
      const stopLossVal = Number.isFinite(Number(item.suggested_stop_loss))
        ? item.suggested_stop_loss
        : Number((item.suggested_buy * 0.94).toFixed(item.decimals));
      const text =
        `[Dip Hunter • สูตร 3 ด่าน] ${sym} (${item.name})\n` +
        `ราคาปัจจุบัน: ${curSym}${fmtPrice(item.price, item.decimals)} | 1Y: ${fmtSignedPct(item.return_1y_pct, 1)} | ย่อ 1-2M: ${fmtSignedPct(item.pullback_pct, 1)}\n` +
        `Dip Score: ${item.dip_score}/100 | ผ่าน ${g.gatesPassed}/3 ด่าน | EMA200: ${curSym}${fmtPrice(item.ema_200, item.decimals)} | RSI(14): ${item.rsi_14} | MACD: ${g.macdFull}\n` +
        `เป้าซื้อ: ${curSym}${buy} | เป้าขาย: ${curSym}${sell} | Stop Loss: ${curSym}${fmtPrice(stopLossVal, item.decimals)}`;
      copyText(text, 'คัดลอกแผนราคาเรียบร้อยแล้ว');
    });

    // Settings Modal
    document.getElementById('btnOpenSettings').addEventListener('click', () => {
      document.getElementById('cfgAppsScriptUrl').value = state.settings.appsScriptUrl;
      document.getElementById('cfgAlertAppUrl').value = state.settings.alertAppUrl;
      document.getElementById('settingsTestResult').className = 'sync-status-box hidden';
      openOverlay('settingsOverlay');
    });
    document.getElementById('btnCloseSettings').addEventListener('click', () => closeOverlay('settingsOverlay'));
    document.getElementById('settingsOverlay').addEventListener('click', (e) => {
      if (e.target.id === 'settingsOverlay') closeOverlay('settingsOverlay');
    });
    document.getElementById('themeGrid').addEventListener('click', (e) => {
      const swatch = e.target.closest('.theme-swatch');
      if (!swatch) return;
      applyTheme(swatch.dataset.themePick);
      saveSettings();
    });
    document.getElementById('btnTestConnection').addEventListener('click', testAppsScriptConnection);
    document.getElementById('btnSaveSettings').addEventListener('click', () => {
      state.settings.appsScriptUrl =
        document.getElementById('cfgAppsScriptUrl').value.trim() || DEFAULT_APPS_SCRIPT_URL;
      state.settings.alertAppUrl =
        document.getElementById('cfgAlertAppUrl').value.trim() || DEFAULT_ALERT_APP_URL;
      document.getElementById('navStockAlertLink').href = state.settings.alertAppUrl;
      saveSettings();
      closeOverlay('settingsOverlay');
      showToast('บันทึกการตั้งค่าแล้ว', 'success');
    });

    // Local JSON File Import (Standalone Local HTML mode)
    const btnImportJson = document.getElementById('btnImportJson');
    const localJsonFileInput = document.getElementById('localJsonFileInput');
    if (btnImportJson && localJsonFileInput) {
      btnImportJson.addEventListener('click', () => {
        localJsonFileInput.value = '';
        localJsonFileInput.click();
      });
      localJsonFileInput.addEventListener('change', (e) => {
        const file = e.target.files?.[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = () => {
          try {
            const parsed = JSON.parse(String(reader.result || ''));
            if (!parsed || !parsed.categories) {
              throw new Error('Invalid screener_results.json schema');
            }
            window.__EMBEDDED_SCREENER_DATA__ = parsed;
            state.data = parsed;
            updateHeaderMeta();
            updateCategoryTabBadges();
            renderCurrentView();
            showToast(`นำเข้าข้อมูล ${file.name} เรียบร้อย`, 'success');
          } catch (err) {
            console.error('Failed to import local JSON:', err);
            showToast('ไฟล์ JSON ไม่ถูกต้อง (ต้องเป็น screener_results.json ของ Dip Hunter)', 'error');
          }
        };
        reader.onerror = () => {
          showToast('ไม่สามารถอ่านไฟล์ JSON ที่เลือกได้', 'error');
        };
        reader.readAsText(file, 'utf-8');
      });
    }

    // PWA Install Prompt (disabled in standalone local HTML mode)
    const btnInstallPwa = document.getElementById('btnInstallPwa');
    if (btnInstallPwa && !window.__LOCAL_STANDALONE__) {
      window.addEventListener('beforeinstallprompt', (e) => {
        e.preventDefault();
        state.deferredInstallPrompt = e;
        btnInstallPwa.classList.remove('hidden');
      });

      btnInstallPwa.addEventListener('click', async () => {
        if (!state.deferredInstallPrompt) return;
        state.deferredInstallPrompt.prompt();
        const choice = await state.deferredInstallPrompt.userChoice;
        if (choice?.outcome === 'accepted') {
          showToast('กำลังติดตั้ง Dip Hunter PWA...', 'success');
        }
        state.deferredInstallPrompt = null;
        btnInstallPwa.classList.add('hidden');
      });
    }
  }

  // =========================================================================
  // BOOTSTRAP
  // =========================================================================

  function init() {
    applyTheme(state.settings.theme);
    const navAlertLink = document.getElementById('navStockAlertLink');
    if (navAlertLink) navAlertLink.href = state.settings.alertAppUrl;
    syncFilterControlsUI();
    bindEvents();
    loadScreenerData(false);

    if (
      !window.__LOCAL_STANDALONE__ &&
      'serviceWorker' in navigator &&
      (location.protocol === 'https:' || location.hostname === 'localhost' || location.hostname === '127.0.0.1')
    ) {
      window.addEventListener('load', () => {
        navigator.serviceWorker.register('./sw.js').catch(() => {});
      });
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
