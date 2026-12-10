/* Portal de emplacamentos. Nao monta HTML por string: todo texto vindo da API entra como no de texto (anti-XSS). */
(() => {
  'use strict';

  // ------------------------------------------------------------ utilidades
  const $ = (s, r = document) => r.querySelector(s);
  const NS = 'http://www.w3.org/2000/svg';
  const nf = new Intl.NumberFormat('pt-BR');
  const num = (n) => (n === null || n === undefined ? '-' : nf.format(n));
  const pct = (n) => (n === null || n === undefined ? '-' : n.toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + '%');
  const ISO = /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?/;
  const data = (s, comHora = false) => {
    const m = ISO.exec(s || '');
    if (!m) return s || '-';
    return `${m[3]}/${m[2]}/${m[1]}` + (comHora && m[4] ? ` ${m[4]}:${m[5]}` : '');
  };
  const mes = (s) => { const [a, m] = s.split('-'); return `${m}/${a.slice(2)}`; };

  function el(tag, attrs = {}, ...filhos) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') n.className = v;
      else if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v === true ? '' : v);
    }
    for (const f of filhos.flat()) {
      if (f === null || f === undefined || f === false) continue;
      n.append(f instanceof Node ? f : document.createTextNode(String(f)));
    }
    return n;
  }
  function svg(tag, attrs = {}, ...filhos) {
    const n = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    for (const f of filhos) n.append(f instanceof Node ? f : document.createTextNode(String(f)));
    return n;
  }
  const limpar = (n) => { while (n.firstChild) n.removeChild(n.firstChild); return n; };
  const anunciar = (t) => { $('#aviso-vivo').textContent = t; };
  const principal = () => $('#principal');

  async function api(caminho, { metodo = 'GET', corpo } = {}) {
    const cab = metodo === 'GET' ? {} : { 'X-Portal': '1', 'Content-Type': 'application/json' };
    const r = await fetch(caminho, { method: metodo, credentials: 'same-origin', headers: cab, body: corpo ? JSON.stringify(corpo) : undefined });
    if (r.status === 401) { mostrarLogin(); throw new Error('sessao'); }
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.erro || j.detail || `Erro ${r.status}`);
    return j;
  }
  const qs = (obj) => { const p = new URLSearchParams(); for (const [k, v] of Object.entries(obj)) if (v !== '' && v !== null && v !== undefined) p.set(k, v); return p.toString(); };

  const erroCartao = (e) => el('div', { class: 'cartao vazio', role: 'alert' }, el('strong', {}, 'Não foi possível carregar'), String(e.message || e));
  const carregando = () => el('p', { class: 'carregando', role: 'status' }, 'Carregando...');
  const vazioBase = () => el('div', { class: 'cartao vazio' }, el('strong', {}, 'A base ainda não tem a primeira carga'),
    'Solte o export (.xlsx ou .csv) na pasta de entrada do servidor. O coletor automático carrega sozinho, em até 2 minutos.');

  // ----------------------------------------------------------- componentes
  const selo = (nivel, texto) => el('span', { class: `selo selo--${nivel}` }, texto);

  function kpi(rotulo, valor, nota, extra) {
    return el('div', { class: 'cartao' }, el('p', { class: 'kpi__rotulo' }, rotulo),
      el('p', { class: 'kpi__valor' }, valor), nota ? el('p', { class: 'kpi__nota' }, nota) : null, extra || null);
  }

  function paginacao(total, pagina, por, aoMudar) {
    const paginas = Math.max(1, Math.ceil(total / por));
    return el('nav', { class: 'paginacao', 'aria-label': 'Paginação' },
      el('span', {}, `${num(total)} registros · página ${pagina} de ${paginas}`),
      el('div', {},
        el('button', { class: 'btn btn--mini', type: 'button', disabled: pagina <= 1, onclick: () => aoMudar(pagina - 1) }, 'Anterior'),
        el('button', { class: 'btn btn--mini', type: 'button', disabled: pagina >= paginas, onclick: () => aoMudar(pagina + 1) }, 'Próxima')));
  }

  function barras(linhas, comparar) {
    const max = Math.max(1, ...linhas.map((l) => l.total));
    return el('ul', { class: 'barras' }, linhas.map((l) => {
      const largura = el('span', {});
      largura.style.width = `${Math.max(1, (100 * l.total) / max)}%`;
      let delta = null;
      if (comparar && l.delta !== undefined) {
        const sinal = l.delta > 0 ? '+' : '';
        delta = el('span', { class: l.delta > 0 ? 'delta--sobe' : l.delta < 0 ? 'delta--desce' : '' },
          ` ${sinal}${num(l.delta)}${l.delta_pct !== null && l.delta_pct !== undefined ? ` (${sinal}${pct(l.delta_pct)})` : ''}`);
      }
      return el('li', {}, el('span', { class: 'rot', title: l.rotulo }, l.rotulo), el('span', { class: 'trilho', 'aria-hidden': 'true' }, largura),
        el('span', { class: 'val' }, `${num(l.total)} · ${pct(l.pct)}`, delta));
    }));
  }

  // grafico empilhado em SVG: participacao (%) ou volume por mes
  function graficoSerie(serie, modo) {
    const grupos = Object.keys(serie.series);
    const L = 44, R = 8, T = 10, B = 26, W = 720, H = 300;
    const n = serie.meses.length;
    const valores = (g) => (modo === 'pct' ? serie.participacao[g] : serie.series[g]);
    const topo = modo === 'pct' ? 100 : Math.max(1, ...serie.totais);
    const passo = (W - L - R) / n, larg = Math.min(46, passo * 0.68);
    const y = (v) => T + (H - T - B) * (1 - v / topo);
    const raiz = svg('svg', { class: 'grafico', viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': modo === 'pct' ? 'Participação mensal por marca, em porcentagem' : 'Volume mensal por marca' });
    for (let i = 0; i <= 4; i++) {
      const v = (topo * i) / 4;
      raiz.append(svg('line', { class: 'eixo', x1: L, x2: W - R, y1: y(v), y2: y(v) }),
        svg('text', { x: L - 6, y: y(v) + 4, 'text-anchor': 'end' }, modo === 'pct' ? `${Math.round(v)}%` : nf.format(Math.round(v))));
    }
    serie.meses.forEach((m, i) => {
      const x = L + passo * i + (passo - larg) / 2;
      let base = 0;
      grupos.forEach((g, gi) => {
        const v = valores(g)[i];
        if (!v) return;
        const r = svg('rect', { class: g === 'Outras' ? 's-outras' : `s${gi % 8}`, x, width: larg, y: y(base + v), height: Math.max(0.5, y(base) - y(base + v)) });
        r.append(svg('title', {}, `${g} · ${mes(m)}: ${modo === 'pct' ? pct(v) : num(v)}`));
        raiz.append(r);
        base += v;
      });
      raiz.append(svg('text', { x: x + larg / 2, y: H - 8, 'text-anchor': 'middle' }, mes(m)));
    });
    const legenda = el('ul', { class: 'legenda' }, grupos.map((g, gi) => {
      const i = el('i', { class: g === 'Outras' ? 'f-outras' : `f${gi % 8}`, 'aria-hidden': 'true' });
      return el('li', {}, i, g);
    }));
    return el('div', {}, raiz, legenda);
  }

  function tabelaSerie(serie) {
    const grupos = Object.keys(serie.series);
    return el('details', {}, el('summary', {}, 'Ver dados em tabela'),
      el('div', { class: 'tabela-wrap' }, el('table', {}, el('caption', {}, 'Volume mensal por grupo'),
        el('thead', {}, el('tr', {}, el('th', { scope: 'col' }, 'Mês'), grupos.map((g) => el('th', { scope: 'col', class: 'num' }, g)))),
        el('tbody', {}, serie.meses.map((m, i) => el('tr', {}, el('th', { scope: 'row' }, mes(m)), grupos.map((g) => el('td', { class: 'num' }, num(serie.series[g][i])))))))));
  }

  // --------------------------------------------------------------- telas
  async function telaPainel() {
    const raiz = limpar(principal()).appendChild(carregando()).parentNode;
    try {
      const p = await api('/api/painel');
      limpar(raiz);
      if (!p.existe) { raiz.append(el('div', { class: 'cab' }, el('h1', {}, 'Painel')), vazioBase()); return; }
      const nivel = { ok: 'ok', atencao: 'atencao', critico: 'critico' }[p.saude] || 'neutro';
      const rotuloSaude = { ok: 'Tudo em ordem', atencao: 'Atenção', critico: 'Crítico' }[p.saude] || p.saude;
      const ex = p.ultima_execucao;
      const exTexto = !ex ? 'Sem execuções' : ex.tipo === 'pulo' ? 'Pulo' : 'Atualização';
      const b = p.backup;
      const backupOk = b.base_integra && b.integro && b.identico;
      raiz.append(
        el('div', { class: 'cab' }, el('div', {}, el('h1', {}, 'Painel'), el('p', { class: 'mudo' }, `Período da fonte: ${p.periodo || '-'}`)), selo(nivel, rotuloSaude)),
        el('div', { class: 'grade grade--kpi' },
          kpi('Emplacamentos na base', num(p.total), `Chave: ${p.chave.join(' + ')}`),
          kpi('Novos na última carga', p.carga_inicial_apenas ? '-' : num(p.novos_ultima_carga),
            p.carga_inicial_apenas ? 'Só existe a carga inicial: ainda não há comparação.' : `Carga de ${data(p.carga_ultima, true)}`),
          kpi('Fonte atualizada em', data(p.fonte_atualizada), p.dias_desde_ultimo_export === null ? '' : `Última execução há ${num(p.dias_desde_ultimo_export)} dia(s)`),
          kpi('Última execução', exTexto, ex ? data(ex.quando, true) : '', ex ? selo(ex.tipo === 'pulo' ? 'atencao' : 'ok', ex.tipo === 'pulo' ? 'Pulada' : 'Concluída') : null),
          kpi('Backup', backupOk ? 'Íntegro' : 'Verificar', `${num(b.quantidade)} cópia(s)${b.espelho_configurado ? ' · espelho ativo' : ' · sem espelho'}`,
            selo(backupOk ? 'ok' : 'critico', backupOk ? 'Idêntico à base' : 'Não confere'))),
        p.alertas.length ? el('ul', { class: 'alertas', 'aria-label': 'Alertas' }, p.alertas.map((a) => el('li', { class: p.saude === 'critico' ? 'critico' : '' }, a))) : null,
        el('div', { class: 'grade grade--2', id: 'painel-graficos' }));
      const alvo = $('#painel-graficos');
      const [m, s] = await Promise.all([api('/api/mercado?dimensao=marca&topo=6'), api('/api/serie')]);
      alvo.append(
        el('section', { class: 'cartao' }, el('h2', {}, 'Participação por marca'), m.disponivel ? barras(m.linhas) : el('p', { class: 'mudo' }, 'A base não tem a coluna de marca.')),
        el('section', { class: 'cartao' }, el('h2', {}, 'Participação mensal'), s.disponivel && s.meses.length ? graficoSerie(s, 'pct') : el('p', { class: 'mudo' }, 'Sem dados de data para montar a série.')));
    } catch (e) { if (e.message !== 'sessao') limpar(raiz).append(erroCartao(e)); }
  }

  const estadoNovos = { carga: 'ultima', marca: '', modelo: '', uf: '', municipio: '', de: '', ate: '', q: '', pagina: 1 };
  async function telaNovos() {
    const raiz = limpar(principal());
    raiz.append(carregando());
    try {
      const opcoes = await api('/api/filtros');
      limpar(raiz);
      const campo = (rot, nome, tipo = 'text', extra = {}) => el('div', extra.classe ? { class: extra.classe } : {}, el('label', { for: `f-${nome}` }, rot),
        el('input', { id: `f-${nome}`, name: nome, type: tipo, value: estadoNovos[nome], autocomplete: 'off', ...(extra.attrs || {}) }));
      const seletor = (rot, nome, valores, primeira) => el('div', {}, el('label', { for: `f-${nome}` }, rot),
        el('select', { id: `f-${nome}`, name: nome }, el('option', { value: '' }, primeira), valores.map((v) => el('option', { value: v, selected: v === estadoNovos[nome] }, v))));
      const cargaSel = el('div', {}, el('label', { for: 'f-carga' }, 'Carga'),
        el('select', { id: 'f-carga', name: 'carga' },
          el('option', { value: 'ultima', selected: estadoNovos.carga === 'ultima' }, 'Última carga'),
          el('option', { value: 'todas', selected: estadoNovos.carga === 'todas' }, 'Todas as cargas'),
          opcoes.cargas.map((c) => el('option', { value: c, selected: estadoNovos.carga === c }, data(c, true)))));
      const form = el('form', { class: 'filtros', role: 'search', 'aria-label': 'Filtros de novos emplacamentos' },
        cargaSel, seletor('Marca', 'marca', opcoes.marca, 'Todas'), seletor('UF', 'uf', opcoes.uf, 'Todas'), seletor('Município', 'municipio', opcoes.municipio, 'Todos'),
        seletor('Modelo', 'modelo', opcoes.modelo, 'Todos'), campo('De', 'de', 'date'), campo('Até', 'ate', 'date'),
        campo('Buscar (mín. 4 caracteres)', 'q', 'search', { classe: 'grande', attrs: { minlength: 4, maxlength: 60, placeholder: 'chassi, placa, modelo, município' } }),
        el('button', { class: 'btn btn--primario', type: 'submit' }, 'Aplicar'),
        el('button', { class: 'btn', type: 'button', id: 'exportar' }, 'Exportar CSV'));
      const resultado = el('div', { 'aria-live': 'polite' });
      raiz.append(el('div', { class: 'cab' }, el('div', {}, el('h1', {}, 'Novos emplacamentos'),
        el('p', { class: 'mudo' }, 'Chassi, contatos, endereço e nome da empresa aparecem mascarados (placa e CNPJ são abertos). Use "Ver completo" para um registro por vez (fica registrado).'))), form, resultado);
      const lerForm = () => { for (const k of ['carga', 'marca', 'modelo', 'uf', 'municipio', 'de', 'ate', 'q']) estadoNovos[k] = form.elements[k].value.trim(); };
      const filtrosApi = () => { const { pagina, ...f } = estadoNovos; return f; };
      form.addEventListener('submit', (ev) => {
        ev.preventDefault(); lerForm(); estadoNovos.pagina = 1;
        // quem busca por chassi/placa quer procurar na base toda, nao so na ultima carga
        if (estadoNovos.q && estadoNovos.carga === 'ultima') { estadoNovos.carga = 'todas'; form.elements.carga.value = 'todas'; anunciar('Busca feita em todas as cargas.'); }
        carregarNovos(resultado);
      });
      $('#exportar').addEventListener('click', () => { lerForm(); const a = el('a', { href: `/api/exportar.csv?${qs(filtrosApi())}`, download: '' }); document.body.append(a); a.click(); a.remove(); anunciar('Exportação iniciada (dados mascarados e registrada). Se passar do limite de linhas, o arquivo vem com PARCIAL no nome.'); });
      carregarNovos(resultado);
    } catch (e) { if (e.message !== 'sessao') limpar(raiz).append(erroCartao(e)); }
  }

  async function carregarNovos(alvo) {
    limpar(alvo).append(carregando());
    try {
      const { pagina, ...f } = estadoNovos;
      const r = await api(`/api/novos?${qs({ ...f, pagina, por: 25 })}`);
      limpar(alvo);
      if (!r.colunas.length) { alvo.append(vazioBase()); return; }
      const prioridade = ['data', 'marca', 'modelo', 'uf', 'municipio', 'chassi', 'placa'].map((p) => r.papeis[p]).filter(Boolean);
      const ordem = [...prioridade, ...r.colunas.map((c) => c.sql).filter((s) => !prioridade.includes(s))];
      const nomes = Object.fromEntries(r.colunas.map((c) => [c.sql, c.original]));
      if (r.carga_inicial) alvo.append(el('ul', { class: 'alertas' }, el('li', {}, 'Esta é a carga inicial da base: ela mostra tudo que já existia, não emplacamentos novos.')));
      if (!r.linhas.length) { alvo.append(el('div', { class: 'cartao vazio' }, el('strong', {}, 'Nenhum registro para esses filtros'), 'Tente ampliar o período ou escolher "Todas as cargas".')); return; }
      const fmt = (sql, v) => (sql === r.papeis.data ? data(v) : v === '' ? '-' : v);
      alvo.append(el('div', { class: 'tabela-wrap' }, el('table', {}, el('caption', {}, `Carga: ${r.carga === 'todas' ? 'todas' : data(r.carga, true)}`),
        el('thead', {}, el('tr', {}, ordem.map((s) => el('th', { scope: 'col' }, nomes[s])), el('th', { scope: 'col' }, 'Detalhe'))),
        el('tbody', {}, r.linhas.map((l) => el('tr', {}, ordem.map((s) => el('td', { class: s === r.papeis.chassi || s === r.papeis.placa ? 'mono' : '' }, fmt(s, l[s]))),
          el('td', {}, el('button', { class: 'btn btn--mini', type: 'button', onclick: () => revelar(l._id, nomes) }, 'Ver completo'))))))));
      alvo.append(paginacao(r.total, r.pagina, r.por, (p) => { estadoNovos.pagina = p; carregarNovos(alvo); }));
      anunciar(`${num(r.total)} registros encontrados.`);
    } catch (e) { if (e.message !== 'sessao') limpar(alvo).append(erroCartao(e)); }
  }

  async function revelar(id, nomes) {
    try {
      const l = await api(`/api/revelar/${id}`, { metodo: 'POST' });
      const lista = limpar($('#dlg-lista'));
      for (const [k, v] of Object.entries(l)) { if (k === '_id') continue; lista.append(el('dt', {}, k === 'primeira_carga' ? 'Primeira carga' : nomes[k] || k), el('dd', {}, v === '' ? '-' : v)); }
      $('#dlg').showModal();
    } catch (e) { if (e.message !== 'sessao') anunciar(e.message); }
  }

  const estadoMercado = { dim: 'marca', de: '', ate: '', comp_de: '', comp_ate: '', modo: 'pct' };
  async function telaMercado() {
    const raiz = limpar(principal());
    const nomesDim = { marca: 'Marca', modelo: 'Modelo', uf: 'UF', municipio: 'Município' };
    const abas = el('div', { class: 'abas', role: 'group', 'aria-label': 'Agrupar por' }, Object.entries(nomesDim).map(([k, n]) =>
      el('button', { type: 'button', 'aria-pressed': String(estadoMercado.dim === k), onclick: () => { estadoMercado.dim = k; telaMercado(); } }, n)));
    const campo = (rot, nome) => el('div', {}, el('label', { for: `m-${nome}` }, rot), el('input', { id: `m-${nome}`, name: nome, type: 'date', value: estadoMercado[nome] }));
    const form = el('form', { class: 'filtros' }, campo('De', 'de'), campo('Até', 'ate'), campo('Comparar: de', 'comp_de'), campo('Comparar: até', 'comp_ate'),
      el('button', { class: 'btn btn--primario', type: 'submit' }, 'Aplicar'));
    form.addEventListener('submit', (ev) => { ev.preventDefault(); for (const k of ['de', 'ate', 'comp_de', 'comp_ate']) estadoMercado[k] = form.elements[k].value; telaMercado(); });
    const corpo = el('div', { class: 'grade' }, carregando());
    raiz.append(el('div', { class: 'cab' }, el('div', {}, el('h1', {}, 'Mercado'), el('p', { class: 'mudo' }, 'Participação e comparativos sobre a base acumulada.')), abas), form, corpo);
    try {
      const f = { de: estadoMercado.de, ate: estadoMercado.ate };
      const comp = estadoMercado.comp_de || estadoMercado.comp_ate ? { comp_de: estadoMercado.comp_de, comp_ate: estadoMercado.comp_ate } : {};
      const [m, s] = await Promise.all([api(`/api/mercado?${qs({ dimensao: estadoMercado.dim, ...f, ...comp, topo: 15 })}`), api(`/api/serie?${qs({ dimensao: estadoMercado.dim, ...f })}`)]);
      limpar(corpo);
      if (!m.disponivel) { corpo.append(el('div', { class: 'cartao vazio' }, el('strong', {}, 'Dimensão indisponível'), 'A base não tem essa coluna.')); return; }
      corpo.append(el('section', { class: 'cartao' }, el('h2', {}, `Por ${nomesDim[estadoMercado.dim].toLowerCase()} · ${num(m.total)} emplacamentos`,
        m.total_comp !== undefined ? ` (comparação: ${num(m.total_comp)})` : ''), m.linhas.length ? barras(m.linhas, m.total_comp !== undefined) : el('p', { class: 'mudo' }, 'Sem registros no período.')));
      if (s.disponivel && s.meses.length) {
        const area = el('div', {});
        const desenhar = () => { limpar(area).append(graficoSerie(s, estadoMercado.modo), tabelaSerie(s)); };
        const alternar = el('div', { class: 'abas', role: 'group', 'aria-label': 'Tipo de gráfico' }, [['pct', 'Participação %'], ['vol', 'Volume']].map(([k, n]) =>
          el('button', { type: 'button', 'aria-pressed': String(estadoMercado.modo === k), onclick: (ev) => { estadoMercado.modo = k; for (const b of ev.currentTarget.parentNode.children) b.setAttribute('aria-pressed', String(b === ev.currentTarget)); desenhar(); } }, n)));
        desenhar();
        corpo.append(el('section', { class: 'cartao' }, el('div', { class: 'cab' }, el('h2', {}, 'Evolução mensal'), alternar), area));
      }
    } catch (e) { if (e.message !== 'sessao') limpar(corpo).append(erroCartao(e)); }
  }

  const estadoAlt = { pagina: 1 };
  async function telaAlteracoes() {
    const raiz = limpar(principal());
    raiz.append(el('div', { class: 'cab' }, el('div', {}, el('h1', {}, 'Alterações'), el('p', { class: 'mudo' }, 'Registros que a fonte corrigiu depois de entrarem na base. A versão anterior fica guardada.'))));
    const lista = el('div', {}, carregando());
    raiz.append(lista);
    try {
      const r = await api(`/api/alteracoes?${qs({ pagina: estadoAlt.pagina, por: 20 })}`);
      limpar(lista);
      if (!r.total) { lista.append(el('div', { class: 'cartao vazio' }, el('strong', {}, 'Nenhuma alteração registrada'), 'Quando a fonte corrigir um registro existente, ele aparece aqui.')); return; }
      lista.append(el('div', { class: 'lista-cards' }, r.linhas.map((a) => el('article', { class: 'cartao' },
        el('h2', {}, el('span', { class: 'mono' }, a.chave), ' · ', data(a.substituido_em, true)),
        a.campos.length ? a.campos.map((c) => el('div', { class: 'mudanca' }, el('strong', {}, c.campo), el('span', { class: 'antes' }, c.antes || '(vazio)'), el('span', { 'aria-hidden': 'true' }, '→'), el('span', { class: 'depois' }, c.depois || '(vazio)')))
          : el('p', { class: 'mudo' }, 'Sem diferença visível nos campos.')))),
        paginacao(r.total, r.pagina, r.por, (p) => { estadoAlt.pagina = p; telaAlteracoes(); }));
    } catch (e) { if (e.message !== 'sessao') limpar(lista).append(erroCartao(e)); }
  }

  const ROTULO_ERRO = { total_diferente: 'Total diferente do card', chave_duplicada: 'Chave repetida com dados diferentes', sem_linhas: 'Export sem linhas',
    formato: 'Arquivo ilegível', metadados: 'Metadados ilegíveis', validacao: 'Recusado pela validação', base_restaurada: 'Base restaurada do backup', backup: 'Falha no backup' };

  function cartaoColetor(c) {
    if (!c.existe) return el('section', { class: 'cartao' }, el('h2', {}, 'Coletor automático'), selo('neutro', 'Sem sinal'),
      el('p', { class: 'mudo' }, 'O coletor ainda não registrou nenhum ciclo. Confira se o serviço do coletor está ligado no servidor.'));
    const nivel = c.parado ? 'critico' : (c.ultimo_erro ? 'atencao' : 'ok');
    const texto = c.parado ? 'Parado' : (c.ultimo_erro ? 'Atenção' : 'Em operação');
    const s = c.ultimo_sucesso, e = c.ultimo_erro;
    return el('section', { class: 'cartao', 'aria-label': 'Coletor automático' }, el('h2', {}, 'Coletor automático'), selo(nivel, texto),
      el('p', { class: 'mudo' }, `Último sinal: ${data(c.batimento, true)} · aguardando: ${num(c.aguardando)} · recusados: ${num(c.rejeitados)}`),
      s ? el('p', {}, `Última carga: ${data(s.quando, true)} · ${num(s.linhas_lidas)} linhas · ${num(s.novos)} novos · ${num(s.alterados)} alterados`) : el('p', { class: 'mudo' }, 'Nenhuma carga automática ainda.'),
      e ? el('p', { role: 'alert' }, `${data(e.quando, true)} · ${ROTULO_ERRO[e.tipo] || e.tipo}: ${e.mensagem}`) : null);
  }

  const ROTULO_ROBO = { prefiltro_diferente: 'Pré-filtro diferente do esperado (nada baixado)', leitura: 'Não li os cards da página', login: 'Login não concluiu',
    tela: 'Tela diferente do esperado', download: 'O Power BI não entregou o arquivo', formato: 'Formato de arquivo inesperado', credenciais: 'Credencial ausente ou inválida', inesperado: 'Erro inesperado' };
  const ROTULO_FOTO = { login: 'Login', apos_login: 'Após o login', menu_caminhoes: 'Dashboard', menu_relatorio: 'Menu ☰ do relatório', exportar_excel: 'EXPORTAR EXCEL',
    menu_tabela: 'Três pontos → menu', dialogo_exportar: 'Diálogo de exportação', falha_1: 'Falha (tentativa 1)', falha_2: 'Falha (tentativa 2)', falha_3: 'Falha (tentativa 3)' };
  function cartaoRobo(r) {
    const titulo = el('h2', {}, 'Robô do BI');
    if (!r.existe) return el('section', { class: 'cartao' }, titulo, selo('neutro', 'Sem sinal'), el('p', { class: 'mudo' }, 'O robô ainda não registrou nenhuma rodada.'));
    const u = r.ultimo || {};
    const nivel = r.sucesso_hoje ? 'ok' : (u.ok === false ? 'atencao' : 'neutro');
    const texto = r.sucesso_hoje ? 'Exportou hoje' : (u.ok === false ? 'Última rodada falhou' : 'Aguardando o horário');
    const fotos = (r.fotos || []).map((f) => {
      const src = `/api/robo/foto/${encodeURIComponent(f.nome)}`, nome = f.nome.replace(/\.png$/, '');
      return el('figure', {}, el('a', { href: src, target: '_blank', rel: 'noopener' }, el('img', { src, alt: `Tela do robô: ${ROTULO_FOTO[nome] || nome}`, loading: 'lazy' })),
        el('figcaption', {}, `${ROTULO_FOTO[nome] || nome} · ${data(f.quando, true)}`));
    });
    return el('section', { class: 'cartao', 'aria-label': 'Robô do BI' }, titulo, selo(nivel, texto),
      el('p', { class: 'mudo' }, `Rodadas hoje: ${num(r.rodadas_hoje)} de 2 · última: ${r.ultima_rodada ? data(r.ultima_rodada, true) : '-'}`),
      u.ok ? el('p', {}, `Arquivo entregue ao coletor: ${num(u.esperado)} registros no card · fonte atualizada em ${u.fonte_atualizada || '-'}`) : null,
      u.ok === false ? el('p', { role: 'alert' }, `${ROTULO_ROBO[u.categoria] || u.categoria}: ${u.motivo || '-'}`) : null,
      fotos.length ? el('div', { class: 'galeria' }, fotos) : el('p', { class: 'mudo' }, 'Sem fotos ainda.'),
      el('p', { class: 'mudo' }, 'As fotos saem com tabelas e campos desfocados de propósito.'));
  }

  async function telaExecucoes() {
    const raiz = limpar(principal());
    raiz.append(el('div', { class: 'cab' }, el('div', {}, el('h1', {}, 'Execuções e saúde'), el('p', { class: 'mudo' }, 'Histórico das rodadas diárias da skill de atualização.'))));
    const alvoColetor = el('div', {});
    raiz.append(alvoColetor);
    api('/api/coletor').then((c) => alvoColetor.append(cartaoColetor(c))).catch((e) => { if (e.message !== 'sessao') alvoColetor.append(erroCartao(e)); });
    const alvoRobo = el('div', {});
    raiz.append(alvoRobo);
    api('/api/robo').then((r) => alvoRobo.append(cartaoRobo(r))).catch((e) => { if (e.message !== 'sessao') alvoRobo.append(erroCartao(e)); });
    const alvo = el('div', {}, carregando());
    raiz.append(alvo);
    try {
      const ex = await api('/api/execucoes?limite=100');
      limpar(alvo);
      if (!ex.length) { alvo.append(vazioBase()); return; }
      const resumo = (e) => (e.tipo === 'pulo' ? `Motivo: ${e.resumo.motivo || '-'}` : `${num(e.resumo.linhas_lidas)} linhas · ${num(e.resumo.novos)} novos · ${num(e.resumo.alterados)} alterados · ${num(e.resumo.complementados)} complementados`);
      alvo.append(el('div', { class: 'tabela-wrap' }, el('table', {}, el('caption', {}, `${ex.length} execuções mais recentes`),
        el('thead', {}, el('tr', {}, ['Quando', 'Tipo', 'Fonte atualizada', 'Total depois', 'Resumo'].map((h) => el('th', { scope: 'col' }, h)))),
        el('tbody', {}, ex.map((e) => el('tr', {}, el('td', {}, data(e.quando, true)), el('td', {}, selo(e.tipo === 'pulo' ? 'atencao' : 'ok', e.tipo === 'pulo' ? 'Pulo' : 'Atualização')),
          el('td', {}, data(e.resumo.fonte_atualizada)), el('td', { class: 'num' }, num(e.resumo.total_depois)), el('td', {}, resumo(e))))))));
    } catch (e) { if (e.message !== 'sessao') limpar(alvo).append(erroCartao(e)); }
  }

  // ------------------------------------------------------- navegacao e acesso
  const ROTAS = { painel: telaPainel, novos: telaNovos, mercado: telaMercado, alteracoes: telaAlteracoes, execucoes: telaExecucoes };
  function rotear() {
    const nome = (location.hash.match(/^#\/(\w+)/) || [])[1];
    const rota = ROTAS[nome] ? nome : 'painel';
    for (const a of document.querySelectorAll('#menu a')) { if (a.dataset.rota === rota) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); }
    document.title = `${$(`#menu a[data-rota="${rota}"]`).textContent} · Emplacamentos`;
    ROTAS[rota]();
    principal().focus({ preventScroll: true });
  }
  function mostrarLogin() { $('#app').hidden = true; $('#login').hidden = false; $('#senha').value = ''; $('#senha').focus(); }
  function mostrarApp() { $('#login').hidden = true; $('#app').hidden = false; rotear(); }

  $('#form-login').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const erro = $('#login-erro'); erro.hidden = true;
    try {
      const r = await fetch('/api/login', { method: 'POST', credentials: 'same-origin', headers: { 'X-Portal': '1', 'Content-Type': 'application/json' }, body: JSON.stringify({ senha: $('#senha').value }) });
      if (r.ok) { $('#senha').value = ''; mostrarApp(); return; }
      const j = await r.json().catch(() => ({}));
      erro.textContent = r.status === 429 ? 'Muitas tentativas. Aguarde alguns minutos.' : r.status === 401 ? 'Senha incorreta.' : (j.detail || 'Não foi possível entrar.');
    } catch { erro.textContent = 'Sem conexão com o servidor.'; }
    erro.hidden = false;
  });
  $('#sair').addEventListener('click', async () => { try { await api('/api/logout', { metodo: 'POST' }); } catch { /* sessao ja encerrada */ } mostrarLogin(); });
  window.addEventListener('hashchange', () => { if (!$('#app').hidden) rotear(); });

  (async () => {
    try { const r = await fetch('/api/eu', { credentials: 'same-origin' }); if (r.ok) mostrarApp(); else mostrarLogin(); } catch { mostrarLogin(); }
  })();
})();
