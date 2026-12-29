const search = document.getElementById('search');
const rows = document.getElementById('rows');

function matching(text) {
  const word = text.trim();
  return PEOPLE.filter((person) => person.name.includes(word) || person.department.includes(word));
}

function render() {
  rows.replaceChildren(...matching(search.value).map((person) => {
    const row = document.createElement('tr');
    for (const key of ['id', 'name', 'department', 'joined', 'extension']) {
      row.insertCell().textContent = person[key];
    }
    return row;
  }));
}

search.addEventListener('input', render);
render();
