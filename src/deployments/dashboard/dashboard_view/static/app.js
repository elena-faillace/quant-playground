// The page script. It does four things:
//   1. draws a chart wherever HTMX has just placed one (a div with a data-chart attribute),
//   2. filters the instrument catalogue as you type,
//   3. lets the "data unavailable" answer from the server show up instead of being dropped,
//   4. switches between the light and dark theme (the button in the top bar).

// The colour of a CSS variable from style.css, so the charts follow the light or dark theme.
const colour = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

// One function per kind of chart: it turns the bars into the main Plotly trace.
// To add a chart, add a function here and an <option> in templates/prices.html.
const priceTrace = {
  candlestick: (bars) => ({
    type: 'candlestick', x: bars.x, open: bars.open, high: bars.high, low: bars.low, close: bars.close,
    increasing: { line: { color: colour('--up') } },
    decreasing: { line: { color: colour('--down') } },
    name: '',
  }),
  ohlc: (bars) => ({
    type: 'ohlc', x: bars.x, open: bars.open, high: bars.high, low: bars.low, close: bars.close,
    increasing: { line: { color: colour('--up') } },
    decreasing: { line: { color: colour('--down') } },
    name: '',
  }),
};

function drawChart(element) {
  const bars = JSON.parse(element.dataset.chart);
  const hasVolume = bars.volume.some((volume) => volume > 0);    // spot currencies have none

  const traces = [priceTrace[bars.kind](bars)];
  if (hasVolume) {
    traces.push({
      type: 'bar', x: bars.x, y: bars.volume, yaxis: 'y2', name: 'Volume',
      marker: { color: colour('--line-strong') },
    });
  }

  const layout = {
    margin: { l: 4, r: 4, t: 4, b: 4 },
    paper_bgcolor: 'rgba(0,0,0,0)',
    plot_bgcolor: 'rgba(0,0,0,0)',
    font: { family: getComputedStyle(document.body).fontFamily, size: 12, color: colour('--muted') },
    showlegend: false,
    hovermode: 'x unified',
    dragmode: 'pan',
    // A category axis puts the bars side by side, so weekends and nights leave no empty gaps.
    xaxis: { type: 'category', nticks: element.clientWidth < 600 ? 3 : 6, tickangle: 0, rangeslider: { visible: false }, showgrid: false, automargin: true },
    yaxis: { side: 'right', domain: hasVolume ? [0.25, 1] : [0, 1], gridcolor: colour('--line'), zeroline: false, automargin: true },
    yaxis2: { side: 'right', domain: [0, 0.18], showgrid: false, showticklabels: false },
  };

  Plotly.react(element, traces, layout, { responsive: true, displayModeBar: false });
}

// HTMX has just put new content in `event.target`: draw any chart inside it.
document.body.addEventListener('htmx:afterSwap', (event) => {
  event.target.querySelectorAll('[data-chart]').forEach(drawChart);
});

// HTMX drops error answers by default. Ours (502, the data API is unavailable) carries a message to show.
document.body.addEventListener('htmx:beforeSwap', (event) => {
  if (event.detail.xhr.status >= 400) {
    event.detail.shouldSwap = true;
    event.detail.isError = false;
  }
});

// ---- The light/dark button. base.html has already set data-theme on <html>; here we flip and remember it. ----

const toggle = document.querySelector('.theme-toggle');
const showToggleLabel = () => { toggle.textContent = document.documentElement.dataset.theme === 'dark' ? 'Light' : 'Dark'; };
showToggleLabel();
toggle.addEventListener('click', () => {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  document.documentElement.dataset.theme = next;
  localStorage.setItem('theme', next);
  showToggleLabel();
  document.querySelectorAll('[data-chart]').forEach(drawChart);    // the charts read their colours when drawn
});

// ---- The instrument catalogue (templates/prices.html) ----

const catalogue = document.querySelector('.catalogue');
if (catalogue) {
  const search = catalogue.querySelector('input[type=search]');

  // Show only the instruments that match the search text, the role and the currency (in every class) and, in the
  // instrument panel, only the chosen class. The class panel counts the matches of each class.
  function filterCatalogue() {
    const text = search.value.trim().toLowerCase();
    const role = catalogue.querySelector('[name=role]:checked').value;
    const currency = catalogue.querySelector('[name=currency]').value;           // '' means any
    const chosen = catalogue.querySelector('[name=category]:checked').value;    // '' means everything
    catalogue.querySelectorAll('.group').forEach((group) => {
      let matching = 0;
      group.querySelectorAll('.exchange').forEach((exchange) => {
        let here = 0;
        exchange.querySelectorAll('.item').forEach((item) => {
          const matches = item.dataset.search.includes(text)
            && (role === 'all' || item.dataset.role === role)
            && (currency === '' || item.dataset.currency === currency);
          item.hidden = !matches;
          here += matches;
        });
        exchange.hidden = here === 0;
        matching += here;
      });
      group.hidden = matching === 0 || (chosen !== '' && group.dataset.group !== chosen);
      const row = catalogue.querySelector(`.cat[data-group="${CSS.escape(group.dataset.group)}"]`);
      row.querySelector('.count').textContent = matching;
      row.hidden = matching === 0;
    });
    const everything = catalogue.querySelector('.cat[data-tone=all] .count');
    everything.textContent = [...catalogue.querySelectorAll('.item')].filter((item) => !item.hidden).length;
  }
  search.addEventListener('input', filterCatalogue);
  catalogue.querySelectorAll('[name=role], [name=category], [name=currency]').forEach((radio) => radio.addEventListener('change', filterCatalogue));
  filterCatalogue();

  // Open the instrument panel at the selected instrument.
  const list = catalogue.querySelector('.list');
  const selected = catalogue.querySelector('[name=symbol]:checked').closest('.item');
  list.scrollTop = selected.offsetTop - list.offsetTop - list.clientHeight / 2;
}
