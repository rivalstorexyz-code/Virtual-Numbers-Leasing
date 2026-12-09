let PRODUCTS_V2 = [],
    REPORT_V2 = {
        vouchers: [],
        wallet: [],
        deposits: []
    };
const monthV2 = d => new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Riyadh',
    year: 'numeric',
    month: '2-digit'
}).format(new Date(d || Date.now())).replace('/', '-');
const currentMonthV2 = () => {
    const p = new Intl.DateTimeFormat('en-CA', {
        timeZone: 'Asia/Riyadh',
        year: 'numeric',
        month: '2-digit'
    }).formatToParts(new Date());
    return p.find(x => x.type === 'year').value + '-' + p.find(x => x.type === 'month').value
};

function dateV2(d) {
    if (!d) return '';
    return new Intl.DateTimeFormat('sv-SE', {
        timeZone: 'Asia/Riyadh'
    }).format(new Date(d)).slice(0, 10)
}

function sarV2(n) {
    return n == null ? 'غير مسجل' : Number(n).toFixed(2) + ' ر.س'
}

function cardsV2(items) {
    return '<div class="ramzon-summary-grid">' + items.map(([k, v]) => '<div class="ramzon-summary-card p-3 bg-slate-800 border border-slate-700 rounded-xl"><small>' + escapeHtml(k) + '</small><div class="text-xl text-amber-300">' + escapeHtml(v) + '</div></div>').join('') + '</div>'
}

let AVERAGE_CODE_SELECTION_V2 = null;
function syncAverageCodeValueV2(pairs){
    const index=pickerIndexV2(),mode=document.querySelector('[name=gen-mode]:checked')?.value;
    const signature=mode==='global'?'global':pairs.join('|');
    if(AVERAGE_CODE_SELECTION_V2?.source===index.source&&AVERAGE_CODE_SELECTION_V2.signature===signature&&AVERAGE_CODE_SELECTION_V2.fx===EXCHANGE_FACTOR)return;
    const prices=pairs.map(k=>{const [c,s]=k.split(':');return index.services.get(c)?.get(s)}).filter(s=>s?.available&&Number(s.cost)>0).map(s=>Number(s.cost));
    if(!prices.length)return;
    const average=prices.reduce((a,b)=>a+b,0)/prices.length;
    document.getElementById('v-value').value=(average*EXCHANGE_FACTOR).toFixed(2);
    let hint=document.getElementById('code-average-hint');
    if(!hint){hint=document.createElement('small');hint.id='code-average-hint';hint.className='block text-xs text-amber-300 mt-1';document.getElementById('v-value').after(hint)}
    hint.textContent='متوسط أسعار الأزواج المحددة بالريال؛ يمكنك تعديله';
    AVERAGE_CODE_SELECTION_V2={source:index.source,signature,fx:EXCHANGE_FACTOR};
}

function economicsV2(v) {
    const fx = v.exchange_rate || EXCHANGE_FACTOR;
    const sale = v.sale_price_sar ?? null;
    const cost = v.supplier_actual_usd ?? v.supplier_estimate_usd;
    const fee = v.gateway_fee_actual_sar ?? v.gateway_fee_estimate_sar;
    return {
        sale,
        cost: cost == null || fee == null ? null : cost * fx + fee,
        estimated: v.supplier_actual_usd == null || v.gateway_fee_actual_sar == null
    }
}

function totalsV2(vs, archive = []) {
    let sales = 0,
        costs = 0,
        missing = 0, saleMissing=0, costMissing=0;
    vs.forEach(v => {
        const e = economicsV2(v);
        if (e.sale == null) saleMissing++; else sales += Number(e.sale);
        if (e.cost == null) costMissing++; else costs += Number(e.cost);
        if (e.sale == null || e.cost == null) missing++;
    });
    archive.forEach(a=>{sales+=Number(a.sale_sar||0);costs+=Number(a.cost_sar||0);missing+=Number(a.missing||0);saleMissing+=Number(a.missing||0);costMissing+=Number(a.missing||0)});
    const count=vs.length+archive.reduce((n,a)=>n+Number(a.quantity||0),0);
    return [
        ['عدد الأكواد', String(count)],
        ['قيمة مبيعات الأكواد', sarV2(count && saleMissing === count ? null : sales)],
        ['التكاليف (تتضمن تقديرات)', sarV2(count && costMissing === count ? null : costs)],
        ['الصافي التقديري', sarV2(missing ? null : sales - costs)],
        ['أكواد بياناتها المالية ناقصة', String(missing)]
    ]
}

function navV2(key, title, content) {
    const b = document.createElement('button');
    b.className = 'ramzon-nav-item';
    b.textContent = title;
    b.dataset.page = key;
    b.onclick = () => showAdminPage(key);
    document.getElementById('ramzon-nav').append(b);
    const sec = document.createElement('section');
    sec.id = 'ramzon-' + key;
    sec.className = 'ramzon-page hidden space-y-4';
    sec.innerHTML = '<h2 class="text-xl font-bold">' + title + '</h2>' + content;
    document.getElementById('ramzon-main').append(sec)
}
async function refreshReportV2() {
    try {
        const r = await adminFetch('/api/v1/admin/report-data');
        if (!r.ok) throw Error();
        REPORT_V2 = await r.json();
        renderReportsV2();
        renderCodesV2();
        renderSalesRankingV2()
    } catch {
        toast('تعذّر تحميل التقارير', 'error')
    }
}

function chartV2(rows, title) {
    const valid = rows.filter(x => Number.isFinite(Number(x[1])) && Number.isFinite(Date.parse(x[0]))).sort((a,b)=>Date.parse(a[0])-Date.parse(b[0]));
    if (!valid.length) return '<p class="p-4 text-slate-400">'+escapeHtml(title)+': لا توجد قراءات مسجلة في الفترة المختارة</p>';
    const from = Date.parse(document.getElementById('report-from').value), to = Date.parse(document.getElementById('report-to').value);
    const start = Math.min(from, Date.parse(valid[0][0])), end = Math.max(to, Date.parse(valid.at(-1)[0]));
    const max = Math.max(1,...valid.map(x=>Number(x[1]))) * 1.1;
    const x = d => 65+(end===start?300:(Date.parse(d)-start)/(end-start)*590);
    const y = n => 210-Number(n)/max*165;
    const labels = [...new Set([start, start+(end-start)/2, end])];
    const ticks = [0,max/2,max];
    const points = valid.map(([d,v])=>x(d)+','+y(v)).join(' ');
    return '<figure class="ramzon-chart bg-slate-800 p-4 rounded-xl"><figcaption>'+escapeHtml(title)+'</figcaption>'+(valid.length===1?'<p class="text-xs text-slate-400 mt-2">قراءة واحدة مسجلة؛ يظهر تغير الرصيد بعد تسجيل قراءات إضافية.</p>':'')+'<svg role="img" aria-label="'+escapeHtml(title)+'" viewBox="0 0 720 265" style="width:100%;max-height:300px;direction:ltr">'+ticks.map(n=>'<path d="M65 '+y(n)+'H655" stroke="#334155"/><text x="55" y="'+(y(n)+4)+'" text-anchor="end" fill="#cbd5e1" font-size="12">'+n.toFixed(1)+'</text>').join('')+'<path d="M65 35V210H655" stroke="#94a3b8" fill="none"/>'+(valid.length>1?'<polyline points="'+points+'" stroke="#34d399" stroke-width="3" fill="none"/>':'')+valid.map(([d,v])=>'<circle cx="'+x(d)+'" cy="'+y(v)+'" r="4" fill="#facc15"><title>'+escapeHtml(d)+': '+Number(v).toFixed(2)+'</title></circle>').join('')+labels.map(d=>'<text x="'+x(new Date(d).toISOString().slice(0,10))+'" y="235" text-anchor="middle" fill="#cbd5e1" font-size="12">'+new Date(d).toISOString().slice(5,10)+'</text>').join('')+'<text x="360" y="258" text-anchor="middle" fill="#cbd5e1" font-size="12">الأيام</text></svg></figure>';
}

function renderReportsV2() {
    const from = document.getElementById('report-from').value,
        to = document.getElementById('report-to').value,
        q = document.getElementById('report-search').value.trim().toLowerCase();
    const within = d => {
        const x = dateV2(d);
        return x && x >= from && x <= to
    };
    const vs = REPORT_V2.vouchers.filter(v => (v.status==='used'||v.status==='retry'||(v.status==='disabled'&&v.used_at)) && within(v.used_at || v.last_failure_at || v.status_updated_at) && (!q || (v.label || '').toLowerCase().includes(q) || (v.code || '').toLowerCase().includes(q)));
    const archived=(REPORT_V2.archive||[]).filter(a=>within(a.day)&&(!q||(a.label||'').toLowerCase().includes(q)));
    const names={};vs.forEach(v=>{const k=v.label||'بدون اسم';names[k]=(names[k]||0)+1});archived.forEach(a=>names[a.label]=(names[a.label]||0)+a.quantity);
    const days = {};
    if (from && to) {
        const cursor = new Date(from + 'T00:00:00Z'),
            end = new Date(to + 'T00:00:00Z');
        for (let i = 0; cursor <= end && i < 3660; i++, cursor.setUTCDate(cursor.getUTCDate() + 1)) days[cursor.toISOString().slice(0, 10)] = 0;
    }
    vs.filter(v => v.status === 'used'||(v.status==='disabled'&&v.used_at)).forEach(v => {
        const d = dateV2(v.used_at);
        days[d] = (days[d] || 0) + 1
    });
    archived.forEach(a=>days[a.day]=(days[a.day]||0)+a.quantity);
    const deposits = REPORT_V2.deposits.filter(x => within(x.date)).reduce((n, x) => n + x.amount_usd, 0);
    const wallet = REPORT_V2.wallet.filter(x => within(x.at));
    document.getElementById('report-body').innerHTML = cardsV2([...totalsV2(vs,archived), ['الشحن المسجل في الفترة', riyal(deposits)],
        ['آخر رصيد مرصود', REPORT_V2.wallet.length ? riyal(REPORT_V2.wallet.at(-1).balance) : 'غير مسجل']
    ]) + '<p class="text-xs text-slate-400">المبيعات محسوبة بسعر الكود المحفوظ وليست تأكيد دفع من سلة. الرسوم تقديرية ما لم تُسجّل فعليًا. تاريخ الرصيد يبدأ من تسجيل القراءات؛ الشحن يسجّل من إيصالك.</p>' + chartV2(wallet.map(x => [dateV2(x.at), Number(x.balance) * EXCHANGE_FACTOR]), 'رصيد المحفظة بالريال') + chartV2(Object.entries(days).sort(), 'استخدام الأكواد') + cardsV2(Object.entries(names).map(([k, n]) => [k, String(n) + ' طلب']))
}
async function depositV2() {
    const amount = Number(document.getElementById('deposit-amount').value),
        date = document.getElementById('deposit-date').value;
    if (!(amount > 0) || !date) return toast('أدخل مبلغًا وتاريخًا', 'error');
    const r = await adminFetch('/api/v1/admin/wallet-deposits', {
        method: 'POST',
        body: JSON.stringify({
            amount_usd: amount,
            date
        })
    });
    if (r.ok) {
        toast('تم تسجيل الشحن', 'success');
        refreshReportV2()
    } else toast('تعذر حفظ الشحن', 'error')
}

function renderCodesV2() {
    const all = REPORT_V2.vouchers;
    const inventory = all.filter(v => v.status === 'unused');
    document.getElementById('inventory-v2').innerHTML = cardsV2(totalsV2(inventory).map(([k, v]) => [k.replace('قيمة مبيعات الأكواد', 'قيمة بيع المخزون التقديرية').replace('الصافي التقديري', 'الربح المتوقع'), v]));
    const month = document.getElementById('used-month-v2').value;
    const vs = all.filter(v => v.status !== 'unused' && (v.status === 'reserved' || dateV2(v.used_at || v.last_failure_at || v.status_updated_at || v.created_at).startsWith(month)));
    vs.sort((a,b)=>Date.parse(b.used_at||b.last_failure_at||b.status_updated_at||b.created_at)-Date.parse(a.used_at||a.last_failure_at||a.status_updated_at||a.created_at));
    USED_VOUCHERS = vs;
    const archived=(REPORT_V2.archive||[]).filter(a=>a.day.startsWith(month));
    document.getElementById('used-summary').innerHTML = cardsV2(totalsV2(vs.filter(v=>v.status==='used'||(v.status==='disabled'&&v.used_at)||v.status==='retry'),archived))+'<p class="text-xs text-slate-400 mt-2">الأكواد المستخدمة تُحذف بعد 45 يومًا من الاستخدام، وتبقى ملخصاتها في التقارير. الأكواد الجديدة لا تُحذف تلقائيًا.</p>';
    renderUsedVouchers()
}
async function productsV2() {
    const r = await adminFetch('/api/v1/admin/store-products');
    if (!r.ok) return;
    PRODUCTS_V2 = (await r.json()).products;
    document.getElementById('product-list-v2').innerHTML = PRODUCTS_V2.map(p => '<article class="p-3 border border-slate-600 rounded-xl">' + (p.image_url ? '<img src="' + escapeHtml(p.image_url) + '" alt="" style="height:120px;max-width:100%;object-fit:contain">' : '') + '<b>' + escapeHtml(p.title) + '</b><p>' + sarV2(p.price) + '</p><a target="_blank" rel="noopener" href="' + escapeHtml(p.url) + '">شراء من سلة</a><button class="m-3" onclick="editProductV2(' + p.id + ')">تعديل</button><button onclick="deleteProductV2(' + p.id + ')">حذف</button></article>').join('');
    document.getElementById('generation-product-v2').innerHTML = '<option value="">اختر المنتج</option>' + PRODUCTS_V2.map(p => '<option value="' + p.id + '">' + escapeHtml(p.title) + '</option>').join('');
    document.getElementById('names-v2').innerHTML = PRODUCTS_V2.map(p => '<option value="' + escapeHtml(p.title) + '">').join('')
}

function editProductV2(id) {
    const p = PRODUCTS_V2.find(p => p.id === id);
    document.getElementById('product-id-v2').value = id;
    for (const k of ['title', 'price', 'url', 'image_url']) document.getElementById('product-' + k + '-v2').value = p[k] || ''
}
async function saveProductV2() {
    const body = {};
    for (const k of ['title', 'price', 'url', 'image_url']) body[k] = document.getElementById('product-' + k + '-v2').value;
    body.price = Number(body.price);
    const id = document.getElementById('product-id-v2').value;
    const old = PRODUCTS_V2.find(p => p.id == id);
    if (old) Object.assign(body, {
        generation: old.generation,
        description: old.description,
        published: old.published
    });
    if (document.getElementById('save-scope-v2').checked) body.generation = generationSettingsV2();
    const r = await adminFetch('/api/v1/admin/store-products' + (id ? '/' + id : ''), {
        method: id ? 'PUT' : 'POST',
        body: JSON.stringify(body)
    });
    if (r.ok) {
        document.getElementById('product-id-v2').value = '';
        toast('تم حفظ المنتج', 'success');
        productsV2()
    } else toast('راجع العنوان والسعر وروابط HTTPS', 'error')
}
async function deleteProductV2(id) {
    if (!confirm('حذف المنتج؟')) return;
    const r = await adminFetch('/api/v1/admin/store-products/' + id, {
        method: 'DELETE'
    });
    if (r.ok) productsV2();
    else toast('تعذر الحذف', 'error')
}

function generationSettingsV2() {
    return {
        mode: document.querySelector('[name=gen-mode]:checked').value,
        value: Number(document.getElementById('v-value').value) / EXCHANGE_FACTOR,
        expires_days: Number(document.getElementById('v-days').value),
        pairs: document.querySelector('[name=gen-mode]:checked').value === 'global' ? CATALOG.countries.flatMap(c => c.services.filter(s => s.available).map(s => c.slug + ':' + s.id)) : [...MATRIX.selectedPairs],
        payment_method: document.getElementById('salla-payment-method').value
    }
}

function applyProductV2() {
    const p = PRODUCTS_V2.find(p => p.id == document.getElementById('generation-product-v2').value);
    if (!p) return;
    document.getElementById('v-label').value = p.title;
    document.getElementById('salla-sale-price').value = p.price;
    const g = p.generation;
    if (!g?.mode) {updateFinancialInfo();return toast('احفظ إعدادات توليد لهذا المنتج من صفحة المنتجات', 'warning');}
    document.querySelector('[name=gen-mode][value="' + g.mode + '"]').checked = true;
    document.getElementById('v-value').value = (Number(g.value||0)*EXCHANGE_FACTOR).toFixed(2);
    document.getElementById('v-days').value = g.expires_days || 0;
    MATRIX.selectedPairs = new Set(g.pairs || []);
    MATRIX.selectedCountries = new Set([...MATRIX.selectedPairs].map(k => k.split(':')[0]));
    MATRIX.selectedServices = new Set([...MATRIX.selectedPairs].map(k => k.split(':')[1]));
    document.getElementById('salla-payment-method').value = g.payment_method || 'mada';
    renderCountryPicker();
    renderServicePicker();
    renderMatrix();
    onModeChange()
}

function renderSalesRankingV2() {
    const out = document.getElementById('sales-ranking-v2');
    if (!out) return;
    const counts = {};
    REPORT_V2.vouchers.filter(v => v.status === 'used').forEach(v => {
        if (v.used_on?.country && v.used_on?.service) {
            const k = v.used_on.country + ':' + v.used_on.service;
            counts[k] = (counts[k] || 0) + 1
        }
    });
    (REPORT_V2.archive||[]).forEach(a=>{if(a.country&&a.service){const k=a.country+':'+a.service;counts[k]=(counts[k]||0)+a.quantity}});
    out.innerHTML = '<p>الأكثر استخدامًا عندنا — اختر لإضافته لواجهة العملاء</p>' + Object.entries(counts).sort((a, b) => b[1] - a[1]).map(([k, n]) => {
        const [c, s] = k.split(':');
        const country = CATALOG.countries.find(x => x.slug === c);
        return '<button class="border border-slate-600 rounded-lg p-3 m-1" data-pair="' + escapeHtml(k) + '">' + flagV2(country || {}) + ' ' + escapeHtml(country?.name || c) + ' — ' + logoV2(s) + ' ' + escapeHtml(findServiceMeta(s)?.name || s) + ' · ' + n + ' مبيعات</button>'
    }).join('');
    out.querySelectorAll('button').forEach(b => b.onclick = () => {
        const [c, s] = b.dataset.pair.split(':');
        document.getElementById('pop-country').value = c;
        document.getElementById('pop-country').dispatchEvent(new Event('change', {
            bubbles: true
        }));
        document.getElementById('pop-service').value = s;
        addPopularItem()
    })
}

function flagV2(c) {
    let code = c.code || '';
    if (code.toUpperCase() === 'GB') code = 'GB';
    return /^[a-z]{2}$/i.test(code) ? '<img alt="' + escapeHtml(code) + '" style="width:22px;height:16px;display:inline-block" src="https://flagcdn.com/' + code.toLowerCase() + '.svg">' : escapeHtml(c.flag || '🌐')
}

function logoV2(s) {
    const known = {
        whatsapp: 'whatsapp',
        facebook: 'facebook',
        google: 'google',
        telegram: 'telegram',
        instagram: 'instagram',
        apple: 'apple',
        discord: 'discord',
        tiktok: 'tiktok',
        amazon: 'amazon',
        uber: 'uber',
        microsoft: 'microsoft', twitter: 'x', twitch: 'twitch', vinted: 'vinted', protonmail: 'protonmail', mcdonalds: 'mcdonalds', aliexpress: 'aliexpress', zalo: 'zalo'
    };
    return known[s] ? '<img alt="" style="width:20px;height:20px;display:inline-block" src="https://cdn.simpleicons.org/' + known[s] + '/94a3b8" onerror="this.hidden=true">' : '<span class="inline-block border rounded p-1 text-xs">' + escapeHtml(s.slice(0, 2).toUpperCase()) + '</span>'
}

function rangeV2(values) {
    const a = values.filter(x => x?.available && Number(x.cost) > 0).map(x => Number(x.cost));
    if (!a.length) return 'غير متوفر';
    const min=Math.min(...a), max=Math.max(...a);
    return Math.abs(max-min)<0.000001 ? riyal(min) : riyal(min)+' — '+riyal(max)
}
// Rebuild indexes only when a refreshed catalog replaces its countries array.
let PICKER_INDEX_V2 = null;
function pickerIndexV2() {
    const source=CATALOG.countries||[];
    if(PICKER_INDEX_V2?.source===source) return PICKER_INDEX_V2;
    const countries=new Map(), services=new Map(), meta=new Map(), allPairs=[];
    for(const c of source){
        countries.set(c.slug,c);const byId=new Map();services.set(c.slug,byId);
        for(const s of c.services||[]){byId.set(s.id,s);
            if(!meta.has(s.id))meta.set(s.id,{id:s.id,name:s.name,icon:s.icon,availableIn:0,totalCount:0,prices:[]});
            const m=meta.get(s.id);if(s.available){m.availableIn++;m.totalCount+=Number(s.count||0);m.prices.push(s);allPairs.push(c.slug+':'+s.id)}
        }
    }
    return PICKER_INDEX_V2={source,countries,services,meta,allPairs};
}
findServiceMeta=function(id){return pickerIndexV2().meta.get(id)||null};
const originalMatrixV2=renderMatrix;
renderCountryPicker=function(){
    const el=document.getElementById('country-picker');if(!el)return;
    const index=pickerIndexV2(),q=MATRIX.countrySearch.toLowerCase(),top=el.scrollTop;
    const countries=index.source.filter(c=>!q||c.name.toLowerCase().includes(q)||c.slug.toLowerCase().includes(q)||(c.code||'').toLowerCase().includes(q));
    el.innerHTML=countries.map(c=>{
        const selected=MATRIX.selectedCountries.has(c.slug);
        const prices=[...MATRIX.selectedServices].map(id=>index.services.get(c.slug)?.get(id));
        return `<button type="button" onclick="toggleCountryPick('${escapeHtml(c.slug)}')" class="flex items-center gap-1.5 p-2 rounded-lg border-2 text-right transition-all ${selected?'border-blue-500 bg-blue-500/10':'border-slate-700 hover:border-slate-500 bg-slate-900/30'}"><span class="text-sm">${flagV2(c)}</span><span class="text-[11px] font-bold truncate flex-1">${escapeHtml(c.name)}</span>${selected?'<span class="text-emerald-400 text-xs">✓</span>':''}${prices.length?'<small>'+rangeV2(prices)+'</small>':''}</button>`;
    }).join('')||'<p class="col-span-full text-center text-slate-500">لا نتائج</p>';
    el.scrollTop=top;document.getElementById('selected-countries-count').textContent=MATRIX.selectedCountries.size;
};
renderServicePicker=function(){
    const el=document.getElementById('service-picker');if(!el)return;
    const index=pickerIndexV2(),q=MATRIX.serviceSearch.toLowerCase(),top=el.scrollTop;
    let source=index.meta;
    if(MATRIX.selectedCountries.size){
        source=new Map();
        for(const slug of MATRIX.selectedCountries){
            for(const s of index.services.get(slug)?.values()||[]){
                if(!source.has(s.id))source.set(s.id,{id:s.id,name:s.name,availableIn:0,totalCount:0,prices:[]});
                const m=source.get(s.id);if(s.available){m.availableIn++;m.totalCount+=Number(s.count||0);m.prices.push(s)}
            }
        }
    }
    const priority=['whatsapp','telegram','facebook','google','instagram','tiktok','twitter','apple','discord'];
    const rank=id=>{const n=priority.indexOf(id);return n<0?999:n};
    const services=[...source.values()].filter(s=>!q||s.name.toLowerCase().includes(q)||s.id.toLowerCase().includes(q)).sort((a,b)=>rank(a.id)-rank(b.id)||b.totalCount-a.totalCount);
    el.innerHTML=services.map(s=>{
        const selected=MATRIX.selectedServices.has(s.id);
        return `<button type="button" onclick="toggleServicePick('${escapeHtml(s.id)}')" class="flex items-center gap-1.5 p-2 rounded-lg border-2 text-right transition-all ${selected?'border-purple-500 bg-purple-500/10':'border-slate-700 hover:border-slate-500 bg-slate-900/30'}"><span class="text-sm">${logoV2(s.id)}</span><div class="flex-1 min-w-0"><div class="text-[11px] font-bold truncate">${escapeHtml(s.name)}</div><div class="text-[9px] text-slate-500">${s.availableIn}/${MATRIX.selectedCountries.size||index.source.length} دولة</div></div>${selected?'<span class="text-emerald-400 text-xs">✓</span>':''}<small>${rangeV2(s.prices)}</small></button>`;
    }).join('')||'<p class="col-span-full text-center text-slate-500">لا نتائج</p>';
    el.scrollTop=top;document.getElementById('selected-services-count').textContent=MATRIX.selectedServices.size;
};

function axisV2(country, service, checked) {
    CATALOG.countries.filter(c => MATRIX.selectedCountries.has(c.slug) && (!country || c.slug === country)).forEach(c => c.services.filter(s => s.available && MATRIX.selectedServices.has(s.id) && (!service || s.id === service)).forEach(s => {
        const k = c.slug + ':' + s.id;
        if (checked) MATRIX.selectedPairs.add(k);
        else MATRIX.selectedPairs.delete(k)
    }));
    renderMatrix()
}
renderMatrix = function() {
    if(document.querySelector('[name=gen-mode]:checked')?.value==='global'){
        document.getElementById('matrix-section').classList.add('hidden');
        document.getElementById('mode-section').classList.remove('hidden');
        document.getElementById('matrix-thead').replaceChildren();
        document.getElementById('matrix-tbody').replaceChildren();
        updateModePreviews();
        return;
    }
    originalMatrixV2();
    if (document.querySelector('[name=gen-mode]:checked')?.value === 'global') document.getElementById('matrix-section').classList.add('hidden');
    document.getElementById('mode-section').classList.remove('hidden');
    const cs = [...MATRIX.selectedCountries].map(x => CATALOG.countries.find(c => c.slug === x)).filter(Boolean);
    document.querySelectorAll('#matrix-thead th').forEach((th, i) => {
        if (!i) return;
        const c = cs[i - 1];
        th.innerHTML = flagV2(c) + ' ' + escapeHtml(c.name) + '<div>' + rangeV2(c.services.filter(s => MATRIX.selectedServices.has(s.id))) + '</div><input aria-label="تحديد الدولة" type="checkbox" ' + (c.services.filter(s => s.available && MATRIX.selectedServices.has(s.id)).every(s => MATRIX.selectedPairs.has(c.slug + ':' + s.id)) ? 'checked' : '') + ' onchange="axisV2(\'' + escapeHtml(c.slug) + '\',null,this.checked)">'
    });
    document.querySelectorAll('#matrix-tbody tr').forEach((tr, i) => {
        const sid = [...MATRIX.selectedServices].sort()[i];
        tr.querySelector('td').innerHTML = logoV2(sid) + ' ' + escapeHtml(findServiceMeta(sid)?.name || sid) + '<div>' + rangeV2(cs.map(c => c.services.find(s => s.id === sid))) + '</div><input aria-label="تحديد البرنامج" type="checkbox" ' + (cs.filter(c => c.services.some(s => s.available && s.id === sid)).every(c => MATRIX.selectedPairs.has(c.slug + ':' + sid)) ? 'checked' : '') + ' onchange="axisV2(null,\'' + escapeHtml(sid) + '\',this.checked)">';
        tr.querySelectorAll('button').forEach(b => b.insertAdjacentHTML('afterbegin', '<input tabindex="-1" type="checkbox" style="pointer-events:none" ' + (b.className.includes('border-emerald') ? 'checked' : '') + '>'))
    })
};
const oldGenerateV2 = generateMatrix;
generateMatrix = async function(btn) {
    const mode = document.querySelector('[name=gen-mode]:checked').value;
    const previousSelection=mode==='global'?{countries:MATRIX.selectedCountries,services:MATRIX.selectedServices,pairs:MATRIX.selectedPairs}:null;
    if (mode === 'global') {
        MATRIX.selectedCountries = new Set(CATALOG.countries.map(c => c.slug));
        MATRIX.selectedServices = new Set(CATALOG.countries.flatMap(c => c.services.filter(s => s.available).map(s => s.id)));
        MATRIX.selectedPairs = new Set(CATALOG.countries.flatMap(c => c.services.filter(s => s.available).map(s => c.slug + ':' + s.id)));
        document.querySelector('[name=gen-mode][value=merged]').checked = true
    }
    if (mode === 'program') { // Reuse the groups request while grouping by service.
        const prior = adminFetch;
        adminFetch = function(url, opts = {}) {
            if (url.endsWith('/generate-matrix')) {
                const b = JSON.parse(opts.body),
                    g = {};
                [...MATRIX.selectedPairs].forEach(k => {
                    const [c, s] = k.split(':');
                    (g[s] ??= {
                        label: document.getElementById('v-label').value || s,
                        pairs: []
                    }).pairs.push({
                        country: c,
                        service: s
                    })
                });
                b.mode = 'groups';
                b.groups = Object.values(g);
                delete b.pairs;
                opts.body = JSON.stringify(b)
            }
            return prior(url, opts)
        };
        try {
            await oldGenerateV2(btn)
        } finally {
            adminFetch = prior
        }
    } else await oldGenerateV2(btn);
    if (mode === 'global') {MATRIX.selectedCountries=previousSelection.countries;MATRIX.selectedServices=previousSelection.services;MATRIX.selectedPairs=previousSelection.pairs;document.querySelector('[name=gen-mode][value=global]').checked = true;}
    refreshReportV2()
};

function initDashboardV2() {
    const style=document.createElement('style');style.textContent=`.ramzon-summary-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;width:100%}.ramzon-summary-card{min-width:0}.ramzon-summary-card small{display:block;line-height:1.6;color:#94a3b8}.ramzon-summary-card .text-xl{white-space:nowrap;margin-top:8px;font-size:1.25rem}.ramzon-chart{width:100%;overflow:hidden}.ramzon-chart svg{display:block}#country-picker button,#service-picker button{flex-wrap:wrap;min-width:0}#country-picker button small,#service-picker button small{flex-basis:100%;font-size:10px;color:#fbbf24;text-align:right}#country-picker button .truncate,#service-picker button .truncate{overflow:visible;white-space:normal;overflow-wrap:anywhere}@media(max-width:480px){.ramzon-summary-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.ramzon-summary-card .text-xl{font-size:1rem}}`;document.head.append(style);
    navV2('products', '🛒 المنتجات', '<input type="hidden" id="product-id-v2"><div class="grid gap-3">' + [
        ['title', 'العنوان', 'text'],
        ['image_url', 'رابط الصورة', 'url'],
        ['url', 'رابط الشراء في سلة', 'url'],
        ['price', 'السعر بالريال', 'number']
    ].map(([k, l, t]) => '<label>' + l + '<input class="w-full bg-slate-800 border p-2 rounded" id="product-' + k + '-v2" type="' + t + '"></label>').join('') + '<label><input type="checkbox" id="save-scope-v2"> حفظ إعدادات التوليد المختارة حاليًا لهذا المنتج</label><button onclick="saveProductV2()">حفظ المنتج</button></div><div id="product-list-v2" class="grid sm:grid-cols-3 gap-3"></div>');
    navV2('reports', '📊 التقارير', '<div class="flex flex-wrap gap-3"><label>من <input class="bg-slate-800 p-2" id="report-from" type="date"></label><label>إلى <input class="bg-slate-800 p-2" id="report-to" type="date"></label><input id="report-search" class="bg-slate-800 p-2" placeholder="اسم المنتج أو الكود"><button onclick="refreshReportV2()">عرض التقرير</button></div><details><summary>تسجيل شحن المحفظة من الإيصال</summary><input id="deposit-amount" class="bg-slate-800 p-2" type="number" placeholder="المبلغ بالدولار"><input id="deposit-date" class="bg-slate-800 p-2" type="date"><button onclick="depositV2()">تسجيل</button></details><div id="report-body" class="space-y-4"></div>');
    const today = dateV2(new Date());
    document.getElementById('report-from').value = currentMonthV2() + '-01';
    document.getElementById('report-to').value = today;
    document.getElementById('deposit-date').value = today;
    const used = document.getElementById('used-summary');
    used.className='mb-4';
    used.insertAdjacentHTML('beforebegin', '<label>الشهر <input type="month" id="used-month-v2" class="bg-slate-900 p-2" onchange="renderCodesV2()"></label>');
    document.getElementById('used-month-v2').value = currentMonthV2();
    loadUsedVouchers = refreshReportV2;
    document.getElementById('vouchers-summary').classList.add('hidden');
    document.getElementById('vouchers-summary').insertAdjacentHTML('beforebegin', '<div id="inventory-v2" class="mb-4"></div>');
    const popular = document.querySelector('[data-ramzon-page=popular]');
    popular.insertAdjacentHTML('afterbegin', '<div id="sales-ranking-v2" class="mb-4"></div>');
    document.getElementById('product-image_url-v2').insertAdjacentHTML('afterend', '<input type="file" accept="image/png,image/jpeg,image/webp" id="product-file-v2">');
    document.getElementById('product-file-v2').onchange = async e => {
        const f = e.target.files[0];
        if (!f) return;
        if (f.size > 1400000 || !['image/png', 'image/jpeg', 'image/webp'].includes(f.type)) return toast('اختر صورة PNG أو JPG أو WebP أقل من 1.4 ميجا', 'error');
        const reader = new FileReader();
        reader.onload = () => document.getElementById('product-image_url-v2').value = reader.result;
        reader.readAsDataURL(f)
    };
    const ms = document.getElementById('mode-section'),
        selector = ms.querySelector('.grid');
    ms.parentElement.insertBefore(selector, ms.parentElement.querySelector('#country-picker').parentElement);
    selector.id = 'modes-v2';
    const heading=ms.querySelector('h3').parentElement;
    selector.before(heading);
    heading.querySelector('span').textContent='1';
    const settingsHeading=document.createElement('h3');
    settingsHeading.className='font-bold mb-3';
    settingsHeading.textContent='إعدادات الكود والكمية';
    ms.prepend(settingsHeading);
    selector.classList.remove('md:grid-cols-3');
    selector.classList.add('md:grid-cols-5');
    selector.insertAdjacentHTML('afterbegin', '<label class="border rounded-xl p-3"><input name="gen-mode" type="radio" value="global" onchange="onModeChange()"> كود موحد كلي</label>');
    selector.querySelector('[value=merged]').parentElement.querySelector('.text-xs').textContent = 'كود مخصص';
    selector.querySelector('[value=separate]').parentElement.remove();
    selector.insertAdjacentHTML('beforeend', '<label class="border rounded-xl p-3"><input name="gen-mode" type="radio" value="program" onchange="onModeChange()"> كود حسب البرنامج</label><label class="border rounded-xl p-3">توليد أكواد للمنتجات<select id="generation-product-v2" class="bg-slate-900 w-full" onchange="applyProductV2()"></select></label>');
    document.getElementById('v-label').setAttribute('list', 'names-v2');
    document.getElementById('v-label').insertAdjacentHTML('afterend', '<datalist id="names-v2"></datalist>');
    document.getElementById('v-label').addEventListener('change', e => {
        const p = PRODUCTS_V2.find(p => p.title === e.target.value);
        if (p) {
            document.getElementById('salla-sale-price').value = p.price;
            updateFinancialInfo()
        }
    });
    const pricing = document.getElementById('salla-pricing-panel');
    const details = document.createElement('details');
    details.innerHTML = '<summary>تسعير سلة ورسوم بوابة الدفع</summary>';
    pricing.before(details);
    details.append(pricing);
    document.getElementById('dashboard-stats').insertAdjacentHTML('afterend', '<p class="text-xs">أكواد حاول العملاء استخدامها ولم تصلهم رسالة التحقق.</p><button onclick="showAdminPage(\'codes\');document.getElementById(\'used-month-v2\').value=currentMonthV2();renderCodesV2()">عرض الأكواد التي فشل استلامها</button>');
    document.querySelectorAll('h2').forEach(h => {
        if (h.textContent.includes('المباعة /')) h.textContent = 'الأكواد — المستخدمة والمحاولات'
    });
    const oldFinance = updateFinancialInfo;
    updateFinancialInfo = function() {
        oldFinance();
        let e = document.getElementById('combined-cost-v2');
        if (!e) {
            document.getElementById('financial-info').insertAdjacentHTML('beforeend', '<div>إجمالي التكلفة (المورد + رسوم سلة)<b id="combined-cost-v2" class="block"></b></div>');
            e = document.getElementById('combined-cost-v2')
        }
        const profit = document.getElementById('profit-label');
        e.textContent = sarV2(Number(document.getElementById('financial-info').dataset.totalCost||0));
    };
    document.querySelector('[name=gen-mode][value=global]').checked = true;
    onModeChange();
    productsV2();
    refreshReportV2();
}

const baseModeV2 = onModeChange;
onModeChange = function() {
    baseModeV2();
    const mode = document.querySelector('[name=gen-mode]:checked').value;
    for (const id of ['country-picker', 'service-picker']) {
        const p = document.getElementById(id);
        p.style.maxHeight = mode === 'global' ? '64px' : '224px';
        p.style.opacity = mode === 'global' ? '.55' : '1';
        p.closest('.mb-4').querySelectorAll('input,button').forEach(e => e.disabled = mode === 'global')
    };
    document.getElementById('matrix-section').classList.toggle('hidden', mode === 'global' || !MATRIX.selectedCountries.size || !MATRIX.selectedServices.size);
    document.getElementById('mode-section').classList.remove('hidden')
};

const previewBaseV2 = updateModePreviews;
updateModePreviews = function() {
    previewBaseV2();
    const mode = document.querySelector('[name=gen-mode]:checked')?.value;
    const count = Number(document.getElementById('v-count').value) || 1;
    if (mode === 'program') document.getElementById('summary-text').textContent = 'كود لكل برنامج × ' + count + ' لكل وحدة = ' + new Set([...MATRIX.selectedPairs].map(k => k.split(':')[1])).size * count + ' كود';
    if (mode === 'global') document.getElementById('summary-text').textContent = 'كود موحد لكل الدول والبرامج المتاحة × ' + count;
};
