const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const FIELDS = [['start', 'time'], ['end', 'time'], ['break', 'number']];
const DAY_MS = 24 * 60 * 60 * 1000;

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

function hours(total) {
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
}

function showHours(sheet) {
  sheet.days.forEach((day, index) => {
    const row = byId('days').rows[index];
    row.querySelector('.hours').textContent = hours(workedMinutes(day));
  });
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
    return row;
  }));
  showHours(sheet);
}

function go(offset) {
  monday = otherWeek(offset);
  render();
}

byId('previous').addEventListener('click', () => go(-1));
byId('next').addEventListener('click', () => go(1));
window.addEventListener('hashchange', () => {
  if (location.hash.slice(1) === monday) return;
  monday = location.hash.slice(1);
  render();
});
render();
