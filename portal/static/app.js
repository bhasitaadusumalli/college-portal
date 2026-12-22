// Ask before anything that removes data or replaces a password.
document.querySelectorAll("form[data-confirm]").forEach((form) => {
  form.addEventListener("submit", (event) => {
    if (!window.confirm(form.dataset.confirm)) event.preventDefault();
  });
});

// Timetable period editor.
const dialog = document.getElementById("slot-dialog");
if (dialog) {
  const form = dialog.querySelector("form");
  const names = ["subject", "faculty", "room"];
  document.querySelectorAll("button.slot").forEach((slot) => {
    slot.addEventListener("click", () => {
      ["day", "period", ...names].forEach((name) => { form.elements[name].value = slot.dataset[name]; });
      document.getElementById("slot-title").textContent = `${slot.dataset.day}, period ${slot.dataset.period}`;
      dialog.showModal();
      form.elements.subject.focus();
    });
  });
  dialog.querySelector("[data-close]").addEventListener("click", () => dialog.close());
  dialog.querySelector("[data-empty]").addEventListener("click", () => {
    names.forEach((name) => { form.elements[name].value = ""; });
    form.requestSubmit();
  });
}

// Save the one-time password list on this computer.
document.querySelectorAll("[data-save-table]").forEach((button) => {
  button.addEventListener("click", () => {
    const rows = [...document.getElementById(button.dataset.saveTable).rows];
    const text = rows.map((row) => [...row.cells].map((cell) =>
      `"${cell.textContent.replaceAll('"', '""')}"`).join(",")).join("\r\n");
    const byteOrderMark = String.fromCharCode(0xfeff); // lets Excel recognise UTF-8 names
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([byteOrderMark + text], { type: "text/csv" }));
    link.download = "temporary-passwords.csv";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  });
});

// Marks filter: changing the year moves to that year's current semester.
document.querySelectorAll("select[data-even]").forEach((semester) => {
  const year = semester.form.elements.year;
  year.addEventListener("change", () => {
    semester.value = String(year.value * 2 - (semester.dataset.even === "1" ? 0 : 1));
  });
});

// Mark sheet: Enter moves down to the next student instead of saving early.
const marks = [...document.querySelectorAll(".sheet input")];
marks.forEach((input, index) => {
  input.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    const next = marks[index + 1] || input.form.querySelector("button.main");
    next.focus();
    if (next.select) next.select();
  });
});

// Attendance sheet: mark everyone at once and keep a running count.
const register = document.querySelector("form[data-attendance]");
if (register) {
  const count = () => {
    const absent = register.querySelectorAll('input[value="A"]:checked').length;
    const present = register.querySelectorAll('input[value="P"]:checked').length;
    register.querySelector("[data-count]").textContent = `${present} present, ${absent} absent.`;
  };
  register.addEventListener("change", count);
  register.querySelectorAll("[data-all]").forEach((button) => {
    button.addEventListener("click", () => {
      register.querySelectorAll(`input[type="radio"][value="${button.dataset.all}"]`).forEach((input) => { input.checked = true; });
      count();
    });
  });
  count();
}

// Send email: search the list, tick people and show how many are chosen.
document.querySelectorAll("[data-ticks]").forEach((list) => {
  const people = [...list.querySelectorAll(".ticks label")];
  const box = (label) => label.querySelector("input");
  const count = () => {
    list.querySelector("[data-ticked]").textContent = `${people.filter((label) => box(label).checked).length} chosen`;
  };
  list.addEventListener("change", count);
  const find = list.querySelector("[data-find]");
  find.addEventListener("input", () => {
    const text = find.value.trim().toLowerCase();
    people.forEach((label) => { label.hidden = !label.textContent.toLowerCase().includes(text); });
  });
  find.addEventListener("keydown", (event) => { if (event.key === "Enter") event.preventDefault(); });
  list.querySelectorAll("[data-tick]").forEach((button) => {
    button.addEventListener("click", () => { // only the people the search is showing
      people.filter((label) => !label.hidden).forEach((label) => { box(label).checked = button.dataset.tick === "1"; });
      count();
    });
  });
  count();
});
