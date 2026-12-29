const PAGE_SIZE = 10;

const search = document.getElementById('search');
const rows = document.getElementById('rows');
const range = document.getElementById('range');
const previous = document.getElementById('previous');
const next = document.getElementById('next');
const headers = document.querySelectorAll('th[data-key]');

const COMPARE = {
  joined: (a, b) => a.joined.localeCompare(b.joined),
  extension: (a, b) => Number(a.extension) - Number(b.extension),
};

const state = load();

function load() {
  const query = new URLSearchParams(location.search);
  return {
    text: query.get('q') || '',
    sort: Object.hasOwn(COMPARE, query.get('sort')) ? query.get('sort') : '',
    descending: query.get('dir') === 'desc',
    page: Math.max(1, Math.trunc(Number(query.get('page'))) || 1),
  };
}

function save() {
  const query = new URLSearchParams();
  if (state.text) query.set('q', state.text);
  if (state.sort) {
    query.set('sort', state.sort);
    query.set('dir', state.descending ? 'desc' : 'asc');
  }
  if (state.page > 1) query.set('page', state.page);
  history.replaceState(null, '', query.size ? `?${query}` : location.pathname);
}

function matching(text) {
  const word = text.trim();
  return PEOPLE.filter((person) => person.name.includes(word) || person.department.includes(word));
}

function sorted(people) {
  if (!state.sort) return people;
  const direction = state.descending ? -1 : 1;
  return [...people].sort((a, b) => direction * COMPARE[state.sort](a, b) || a.id - b.id);
}

function render() {
  const people = sorted(matching(state.text));
  const lastPage = Math.max(1, Math.ceil(people.length / PAGE_SIZE));
  state.page = Math.min(state.page, lastPage);
  const from = (state.page - 1) * PAGE_SIZE;
  const shown = people.slice(from, from + PAGE_SIZE);

  rows.replaceChildren(...shown.map((person) => {
    const row = document.createElement('tr');
    for (const key of ['id', 'name', 'department', 'joined', 'extension']) {
      row.insertCell().textContent = person[key];
    }
    return row;
  }));
  range.textContent = people.length
    ? `${from + 1}〜${from + shown.length}件 / 全${people.length}件`
    : '0件';
  previous.disabled = state.page === 1;
  next.disabled = state.page === lastPage;
  for (const header of headers) {
    const active = header.dataset.key === state.sort;
    const order = state.descending ? 'descending' : 'ascending';
    header.setAttribute('aria-sort', active ? order : 'none');
  }
  save();
}

function update(change) {
  Object.assign(state, change);
  render();
}

search.addEventListener('input', () => update({ text: search.value, page: 1 }));
previous.addEventListener('click', () => update({ page: state.page - 1 }));
next.addEventListener('click', () => update({ page: state.page + 1 }));
for (const header of headers) {
  header.querySelector('button').addEventListener('click', () => {
    const sort = header.dataset.key;
    update({ sort, descending: state.sort === sort && !state.descending, page: 1 });
  });
}

search.value = state.text;
render();
