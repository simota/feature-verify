const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const FIELDS = [['start', 'time'], ['end', 'time'], ['break', 'number']];
const DAY_MS = 24 * 60 * 60 * 1000;
const LONG_DAY = 10 * 60;

const byId = (id) => document.getElementById(id);
const sheets = JSON.parse(localStorage.getItem('sheets') || '{}');
let monday = location.hash.slice(1) || mondayOf(new Date());

function mondayOf(date) {
  const day = Date.UTC(date.getFullYear(), date.getMonth(), date.getDate());
  return isoDate(day - ((date.getDay() + 6) % 7) * DAY_MS);
}

function isoDate(ms) {
  return new Date(ms).toISOString().slice(0, 10);
}

function otherWeek(offset) {
  return isoDate(Date.parse(monday) + offset * 7 * DAY_MS);
}

function sheetOf(week) {
  return sheets[week] || { days: DAYS.map(() => ({ start: '', end: '', break: '' })) };
}

function save(sheet) {
  sheets[monday] = sheet;
  localStorage.setItem('sheets', JSON.stringify(sheets));
}

function minutes(time) {
  const [hour, minute] = time.split(':').map(Number);
  return hour * 60 + minute;
}

function workedMinutes(day) {
  if (!day.start || !day.end) return 0;
  let worked = minutes(day.end) - minutes(day.start);
  if (worked < 0) worked += 24 * 60;
  return Math.max(0, worked - Number(day.break));
}

function toQuarter(total) {
  return Math.round(total / 15) * 15;
}

function hours(total) {
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
}

function showHours(sheet) {
  let total = 0;
  sheet.days.forEach((day, index) => {
    const row = byId('days').rows[index];
    const worked = workedMinutes(day);
    total += worked;
    row.querySelector('.hours').textContent = hours(toQuarter(worked));
    row.querySelector('.note').textContent = toQuarter(worked) > LONG_DAY ? 'Long day' : '';
  });
  byId('total').textContent = hours(toQuarter(total));
}

function showStatus(sheet) {
  byId('status').textContent = sheet.submitted ? 'Submitted' : '';
  byId('submit').disabled = Boolean(sheet.submitted);
  byId('copy').disabled = Boolean(sheet.submitted);
}

function render() {
  const sheet = sheetOf(monday);
  location.hash = monday;
  byId('week').textContent = `Week of ${monday}`;
  byId('days').replaceChildren(...sheet.days.map((day, index) => {
    const row = document.createElement('tr');
    row.insertCell().textContent = DAYS[index];
    for (const [field, type] of FIELDS) {
      const input = document.createElement('input');
      input.type = type;
      input.min = 0;
      input.value = day[field];
      input.setAttribute('aria-label', `${DAYS[index]} ${field}`);
      input.addEventListener('input', () => {
        day[field] = input.value;
        save(sheet);
        showHours(sheet);
      });
      row.insertCell().append(input);
    }
    row.insertCell().className = 'hours';
    row.insertCell().className = 'note';
    return row;
  }));
  showHours(sheet);
  showStatus(sheet);
}

function copyLastWeek() {
  const sheet = sheetOf(monday);
  const before = sheetOf(otherWeek(-1));
  const isEmpty = (day) => !day.start && !day.end;
  sheet.days.forEach((day, index) => {
    if (isEmpty(day) && !isEmpty(before.days[index])) Object.assign(day, before.days[index]);
  });
  save(sheet);
  render();
}

function submitWeek() {
  const sheet = sheetOf(monday);
  sheet.submitted = true;
  save(sheet);
  for (const input of byId('days').querySelectorAll('input')) input.readOnly = true;
  showStatus(sheet);
}

function go(offset) {
  monday = otherWeek(offset);
  render();
}

byId('previous').addEventListener('click', () => go(-1));
byId('next').addEventListener('click', () => go(1));
byId('copy').addEventListener('click', copyLastWeek);
byId('submit').addEventListener('click', submitWeek);
window.addEventListener('hashchange', () => {
  if (location.hash.slice(1) === monday) return;
  monday = location.hash.slice(1);
  render();
});
render();
