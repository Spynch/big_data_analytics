"use strict";

const $ = selector => document.querySelector(selector);
const view = $("#view");
const formatter = new Intl.NumberFormat("ru-RU", {maximumFractionDigits: 2});
const number = n => n == null ? "—" : formatter.format(n);
const money = n => n == null ? "—" : number(n) + " ₽";
const date = iso => iso ? iso.split("-").reverse().join(".") : "—";
const shortDate = iso => date(iso).slice(0, 5);
const months = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];
const monthLabel = iso => months[Number(iso.slice(5, 7)) - 1] + " " + iso.slice(2, 4);
const escapeText = text => String(text ?? "—").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
const empty = '<p class="empty">В выбранном периоде нет данных</p>';
let data;
let selectedTour;
const plots = [];

function title(name, description) {
  return `<div class="title">
    <div><h1>${name}</h1><p>${description}</p></div>
    <div class="stamp">Срез на ${date(data.today)}</div>
  </div>`;
}

function metric(label, value, main = false) {
  return `<article class="metric ${main ? "main" : ""}"><span>${label}</span><strong>${value}</strong></article>`;
}

function table(headers, rows, css = "") {
  if (!rows.length) return empty;
  return `<div class="scroll"><table class="${css}">
    <thead><tr>${headers.map(h => `<th scope="col">${h}</th>`).join("")}</tr></thead>
    <tbody>${rows.map(row => `<tr>${row.map(c => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody>
  </table></div>`;
}

function bars(pairs, format = number, css = "") {
  if (!pairs.length) return empty;
  const max = Math.max(1, ...pairs.map(([, value]) => value));
  return `<div class="bars ${css}">${pairs.map(([label, value]) => `<div>
    <div class="bar-label"><span>${escapeText(label)}</span><b>${format(value)}</b></div>
    <div class="track"><div style="width:${value * 100 / max}%"></div></div>
  </div>`).join("")}</div>`;
}

// Ось X — календарное время. Для цены тарифа используем ступени:
// значение сохраняется до дня следующего пересчёта.
function line(id, points, {unit = "", step = false, monthly = false} = {}) {
  const box = document.getElementById(id);
  if (!points.length) {
    box.innerHTML = empty;
    return;
  }
  const draw = () => {
    const w = box.clientWidth, h = box.clientHeight;
    const left = unit ? 59 : 19, right = w - 10, bottom = h - 30, top = 14;
    const dates = points.map(p => Date.parse(p.day));
    const values = points.map(p => p.value);
    const first = dates[0], span = dates.at(-1) - first;
    const min = unit ? Math.min(...values) : 0;
    const max = Math.max(...values);
    const raw = Math.max(1, (max - min) / 4);
    const base = 10 ** Math.floor(Math.log10(raw));
    const tick = Math.ceil(raw / base) * base;
    const low = Math.max(0, Math.floor(min / tick) * tick - (min === max ? tick : 0));
    const high = Math.max(low + tick, Math.ceil(max / tick) * tick);
    const x = t => left + (span ? (t - first) / span : 0.5) * (right - left);
    const y = v => bottom - (v - low) / (high - low) * (bottom - top);
    let svg = "";
    for (let v = low; v <= high; v += tick) {
      svg += `<line x1="${left}" y1="${y(v)}" x2="${right}" y2="${y(v)}" stroke="#dce5e4" stroke-dasharray="4 4"/>
        <text x="${left - 8}" y="${y(v) + 4}" text-anchor="end">${number(v)}</text>`;
    }
    const labels = span ? Math.max(1, Math.min(points.length - 1, Math.floor((right - left) / 90))) : 0;
    for (let j = 0; j <= labels; ++j) {
      const t = first + span * j / (labels || 1);
      const iso = new Date(t).toISOString().slice(0, 10);
      const anchor = !labels ? "middle" : !j ? "start" : j === labels ? "end" : "middle";
      const label = monthly ? monthLabel(iso) : step ? date(iso) : shortDate(iso);
      svg += `<text x="${x(t)}" y="${h - 3}" text-anchor="${anchor}">${label}</text>`;
    }
    const path = values.map((v, i) => {
      const pos = x(dates[i]);
      return !i ? `M${pos},${y(v)}` : step ? `H${pos}V${y(v)}` : `L${pos},${y(v)}`;
    }).join(" ");
    svg += `<path d="${path} L${x(dates.at(-1))} ${bottom} L${x(first)} ${bottom} Z" fill="#e1f3eb"/>
      <path d="${path}" fill="none" stroke="#087966" stroke-width="2.5" stroke-linejoin="round"/>`;
    values.forEach((v, i) => {
      if (unit || v || points.length === 1) {
        svg += `<circle cx="${x(dates[i])}" cy="${y(v)}" r="3.7" fill="#087966"/>`;
      }
    });
    box.innerHTML = `<svg role="img" aria-label="${box.getAttribute("aria-label")}" viewBox="0 0 ${w} ${h}">${svg}</svg>`;
    box.onpointermove = e => {
      const t = first + (e.clientX - box.getBoundingClientRect().left - left) / (right - left) * span;
      let i = dates.findLastIndex(d => d <= t);
      if (i < 0) i = 0;
      if (!step && dates[i+1] - t < t - dates[i]) i++;
      const p = points[i];
      const tip = $("#tip");
      tip.textContent = `${monthly ? monthLabel(p.day) : date(p.day)} · ${number(p.value)} ${unit}`;
      tip.hidden = false;
      tip.style.left = Math.min(e.clientX + 10, innerWidth - tip.offsetWidth - 8) + "px";
      tip.style.top = Math.max(5, e.clientY - 43) + "px";
    };
    box.onpointerleave = () => { $("#tip").hidden = true; };
  };
  plots.push(draw);
  draw();
}

function overview() {
  const kpis = data.booking_kpis;
  const bookings = data.bookings || [];
  const daily = data.daily || [];
  const period = daily.length ? `${date(daily[0].day)} — ${date(daily.at(-1).day)}` : "За всё время";
  view.innerHTML = title("Бронирования", "Операционные показатели на дату создания заказа") + `
    <div class="metrics">
      ${metric("Средняя стоимость тура", money(kpis.average_price), true)}
      ${metric("Всего бронирований", number(kpis.booking_count))}
      ${metric("Общая стоимость туров", money(kpis.total_amount))}
    </div>
    <div class="grid">
      <article>
        <h2>Новые бронирования</h2><p>Заказов в день · ${period}</p>
        <div class="plot" id="daily" aria-label="Число бронирований по дням"></div>
      </article>
      <article>
        <h2>Топ-5 направлений</h2><p>Количество бронирований по странам</p>
        ${bars((data.destinations || []).map(d => [d.destination, d.n]))}
      </article>
    </div>
    <article>
      <h2>Стоимость в момент бронирования</h2><p>Суммы за все услуги в рублях, включая обратный билет</p>
      ${table(["Бронь", "Создана", "Тур", "Страна", "Перелёты", "Проживание", "Визы", "Итого"],
        bookings.map(b => [`№ ${b.booking_id}`, date(b.booked_on), b.tour_id, escapeText(b.destination),
          number(b.flights), number(b.hotels), number(b.visas), `<b>${number(b.total)}</b>`]))}
    </article>`;
  line("daily", daily.map(d => ({day: d.day, value: d.n})));
}

function hotels() {
  const rows = data.hotels || [];
  const keys = Object.keys(rows[0]?.months || {});
  const peak = Math.max(1, ...rows.flatMap(h => Object.values(h.months)));
  const kpis = data.hotel_kpis;
  view.innerHTML = title("Загрузка отелей", `С ${date(data.since)} до сегодняшнего дня · только прошедшие ночи`) + `
    <div class="metrics">
      ${metric("Всего ночей", number(kpis.nights), true)}
      ${metric("Проживаний", number(kpis.stays))}
      ${metric("Среднее число ночей", number(kpis.average_nights))}
    </div>
    <article>
      <div class="panel-head">
        <div><h2>Ночи по месяцам</h2><p>Отели упорядочены по числу ночей за последний год</p></div>
        <div class="legend">0 ${[0,1,2,3,4,5].map(i => `<i class="level${i}"></i>`).join("")} ${peak}</div>
      </div>
      ${rows.length ? `<div class="scroll"><table class="heat">
        <thead><tr><th>Отель</th>${keys.map(k => `<th>${monthLabel(k)}</th>`).join("")}<th>Всего</th></tr></thead>
        <tbody>${rows.map(h => `<tr><td>${escapeText(h.hotel)}</td>
          ${keys.map(k => `<td class="level${Math.ceil(5*h.months[k]/peak)}">${h.months[k]}</td>`).join("")}
          <td><b>${h.nights}</b></td></tr>`).join("")}</tbody>
      </table></div>` : empty}
    </article>
    <article>
      <h2>Средняя длительность проживания</h2>
      <p>В ночах, по непрерывным проживаниям в пределах периода</p>
      ${bars(rows.filter(h => h.stays).sort((a,b) => b.duration - a.duration)
        .map(h => [h.hotel, h.duration]), number, "hotel-bars")}
    </article>`;
}

function trends() {
  const history = data.history || [];
  const tours = [...new Set(history.map(p => p.tour_id))];
  if (!tours.includes(selectedTour)) selectedTour = tours[0];
  const prices = history.filter(p => p.tour_id === selectedTour);
  const series = prices.map(p => ({day: p.validfrom, value: p.total}));
  if (series.length && series.at(-1).day < data.today &&
      (!prices.at(-1).validto || prices.at(-1).validto >= data.today)) {
    series.push({day: data.today, value: series.at(-1).value});
  }
  view.innerHTML = title("История цен", "Как менялись тарифы и состав туристических пакетов") + `
    <article>
      <div class="panel-head">
        <div><h2>Полная стоимость тура</h2><p>Перелёты, проживание и визы · ₽</p></div>
        <select id="tour" aria-label="Выберите тур">
          ${tours.map(id => `<option value="${id}" ${id === selectedTour ? "selected" : ""}>Тур № ${id}</option>`).join("")}
        </select>
      </div>
      <div class="plot" id="price" aria-label="Стоимость пакета в рублях по периодам"></div>
    </article>
    <div class="grid">
      <article>
        <h2>Средняя цена авиабилета</h2><p>Тарифы на конец месяца или на сегодня, ₽</p>
        <div class="plot" id="tickets" aria-label="Средняя цена билета по месяцам"></div>
      </article>
      <article>
        <h2>Сезонность туров</h2><p>Средняя стоимость при бронировании по кварталу начала поездки</p>
        ${bars(data.seasons.map(s => [`${s.quarter}-й квартал`, s.price]), money)}
      </article>
    </div>
    <article><h2>Периоды действия цены${selectedTour ? " · тур № " + selectedTour : ""}</h2>
      ${table(["С", "По", "Стоимость", "Изменение"], prices.map(p => {
        const diff = p.change_rub;
        return [date(p.validfrom), p.validto ? date(p.validto) : "Сегодня", money(p.total),
          (diff > 0 ? "+" : "") + money(diff)];
      }))}
    </article>`;
  $("#tour").onchange = e => { selectedTour = Number(e.target.value); render(); };
  line("price", series, {unit: "₽", step: true});
  line("tickets", (data.tickets || []).map(t => ({day: t.month, value: t.price})), {unit: "₽", monthly: true});
}

function render() {
  if (!data) return;
  plots.length = 0;
  $("#tip").hidden = true;
  const hash = ["#hotels", "#trends"].includes(location.hash) ? location.hash : "#overview";
  document.querySelectorAll("nav a").forEach(a => {
    if (a.hash === hash) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
  ({"#overview": overview, "#hotels": hotels, "#trends": trends})[hash]();
  document.title = $("h1").textContent + " · Маршрут";
}

async function refresh() {
  $("#refresh").disabled = true;
  try {
    const response = await fetch("/api/data");
    if (!response.ok) throw Error(response.status);
    data = await response.json();
    $("#status").hidden = true;
    render();
  } catch (error) {
    console.error(error);
    $("#status").textContent = "Не удалось обновить данные. Проверьте подключение и повторите попытку.";
    $("#status").hidden = false;
  } finally {
    $("#refresh").disabled = false;
  }
}

$("#refresh").onclick = refresh;
window.addEventListener("hashchange", render);
window.addEventListener("resize", () => plots.forEach(draw => draw()));
refresh();
