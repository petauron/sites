"use strict";

const chinese = document.documentElement.lang === "zh-CN";

const filters = document.querySelector("[data-filters]");
if (filters) {
  const buttons = [...filters.querySelectorAll("button")];
  const items = [...document.querySelectorAll("[data-kind]")];
  const status = document.querySelector("[data-filter-count]");
  const query = document.querySelector("[data-filter-query]");
  const empty = document.querySelector("[data-filter-empty]");
  let active = "all";

  function filterItems() {
    const keyword = query?.value.trim().toLocaleLowerCase() || "";
    for (const item of items) {
      const tags = item.dataset.kind.split(/\s+/);
      const matchesCategory = active === "all" || tags.includes(active);
      const matchesQuery = !keyword || item.textContent.toLocaleLowerCase().includes(keyword);
      item.hidden = !matchesCategory || !matchesQuery;
    }
    const visible = items.filter((item) => !item.hidden).length;
    if (empty) empty.hidden = visible !== 0;
    if (!status) return;
    const coat = items[0]?.classList.contains("coat-card");
    if (coat) {
      const grid = items[0].parentElement;
      if (visible < 3) grid.dataset.limited = String(visible);
      else delete grid.dataset.limited;
    }
    const unit = status.dataset.countLabel || (chinese ? (coat ? "种花色" : "条资料") : (coat ? "coat entries" : "resources"));
    status.textContent = chinese
      ? "显示 " + visible + " / " + items.length + " " + unit
      : "Showing " + visible + " of " + items.length + " " + unit;
  }
  filters.addEventListener("click", (event) => {
    const selected = event.target.closest("button");
    if (!selected) return;
    active = selected.value;
    for (const button of buttons) button.setAttribute("aria-pressed", button === selected);
    filterItems();
  });
  query?.addEventListener("input", filterItems);
}

const timeline = document.querySelector("[data-timeline]");
if (timeline) {
  timeline.addEventListener("click", (event) => {
    const selected = event.target.closest("button");
    if (!selected) return;
    for (const button of timeline.querySelectorAll("button")) button.setAttribute("aria-pressed", button === selected);
    for (const section of timeline.querySelectorAll("[data-phase]")) section.hidden = section.dataset.phase !== selected.value;
  });
}

const checklist = document.querySelector("[data-checklist]");
if (checklist) {
  const key = "glider-club-prep-v1";
  const boxes = [...checklist.querySelectorAll('input[type="checkbox"]')];
  const count = checklist.querySelector("output");
  let checked = [];
  try {
    const saved = JSON.parse(localStorage.getItem(key) || "[]");
    if (Array.isArray(saved)) checked = saved;
  } catch {}
  for (const box of boxes) box.checked = checked.includes(box.value);

  function renderChecklist() {
    const selected = boxes.filter((box) => box.checked).map((box) => box.value);
    count.textContent = chinese ? "已准备 " + selected.length + " / " + boxes.length : selected.length + " of " + boxes.length + " ready";
    try { localStorage.setItem(key, JSON.stringify(selected)); } catch {}
  }
  checklist.addEventListener("change", renderChecklist);
  checklist.querySelector("[data-clear]").addEventListener("click", () => {
    for (const box of boxes) box.checked = false;
    renderChecklist();
  });
  renderChecklist();
}

const quiz = document.querySelector("[data-quiz]");
if (quiz) {
  const form = quiz.querySelector("form");
  const allQuestions = [...quiz.querySelectorAll("fieldset")];
  const topic = quiz.querySelector("[data-quiz-topic]");
  const topicKey = "glider-club-quiz-topic-v1";
  const runKey = "glider-club-quiz-run-v2";
  const progress = quiz.querySelector("progress");
  const count = quiz.querySelector("[data-progress]");
  const feedback = quiz.querySelector("[data-feedback]");
  const submit = quiz.querySelector("[type=submit]");
  const finish = quiz.querySelector("[data-finish]");
  const next = quiz.querySelector("[data-next]");
  const review = finish.querySelector("[data-review]");
  let questions = [];
  let index = 0;
  let answers = [];
  let draft = null;

  function saveRun() {
    try {
      sessionStorage.setItem(runKey, JSON.stringify({topic: topic.value, index, answers, draft}));
    } catch {}
  }

  function showAnswer(question, focusNext) {
    const value = answers[index];
    const correct = question.dataset.correct === value;
    for (const input of question.querySelectorAll("input")) {
      input.checked = input.value === value;
      input.disabled = true;
      input.closest("label").classList.toggle("correct", input.value === question.dataset.correct);
      input.closest("label").classList.toggle("wrong", input.checked && !correct);
    }
    const intro = chinese ? (correct ? "答对了。 " : "再认识一个细节。 ") : (correct ? "That’s right. " : "Here’s the detail. ");
    feedback.textContent = intro + question.dataset.explanation;
    question.querySelector("[data-quiz-detail]").hidden = false;
    progress.value = index + 1;
    submit.hidden = true;
    next.hidden = false;
    next.textContent = index + 1 < questions.length
      ? (chinese ? "下一题" : "Next question")
      : (chinese ? "看结果" : "See result");
    if (focusNext) next.focus();
  }

  function showQuestion(focusHeading) {
    const question = questions[index];
    form.hidden = false;
    finish.hidden = true;
    for (const option of allQuestions) option.hidden = option !== question;
    progress.value = index;
    count.textContent = chinese ? "第 " + (index + 1) + " / " + questions.length + " 题" : "Question " + (index + 1) + " of " + questions.length;
    feedback.textContent = "";
    question.querySelector("[data-quiz-detail]").hidden = true;
    submit.hidden = false;
    next.hidden = true;
    if (answers[index] !== undefined) showAnswer(question, false);
    else {
      for (const input of question.querySelectorAll("input")) input.checked = input.value === draft;
    }
    if (focusHeading) question.querySelector("legend").focus();
  }

  function showResult(focusHeading) {
    form.hidden = true;
    finish.hidden = false;
    progress.value = questions.length;
    count.textContent = chinese ? "答题完成" : "Quiz complete";
    let score = 0;
    const list = review.querySelector("ul");
    list.replaceChildren();
    questions.forEach((question, position) => {
      if (question.dataset.correct === answers[position]) {
        score++;
        return;
      }
      const item = document.createElement("li");
      const link = document.createElement("a");
      link.href = question.querySelector("[data-quiz-detail] a").href;
      link.textContent = question.querySelector("legend").textContent;
      item.append(link);
      list.append(item);
    });
    review.hidden = score === questions.length;
    const guide = finish.querySelector("[data-topic-guide]");
    const topicGuides = {
      all: ["reading.html", "找一篇专题", "Find a field note"],
      coat: ["atlas.html", "去图鉴", "Open the atlas"],
      nature: ["behaviour.html", "探索野外习性", "Explore life in the wild"],
      care: ["care.html", "打开饲养手册", "Open the care handbook"],
    };
    const [route, zh, en] = topicGuides[topic.value];
    guide.href = route;
    guide.textContent = chinese ? zh : en;
    const heading = finish.querySelector("h3");
    heading.textContent = chinese ? "你答对了 " + score + " / " + questions.length + " 题" : "You got " + score + " of " + questions.length;
    if (focusHeading) heading.focus();
  }

  function start(saved, focusHeading = false) {
    questions = allQuestions.filter((question) => topic.value === "all" || question.dataset.topic === topic.value);
    progress.max = questions.length;
    index = 0;
    answers = [];
    draft = null;
    form.reset();
    for (const input of form.querySelectorAll("input")) {
      input.disabled = false;
      input.closest("label").classList.remove("correct", "wrong");
    }
    if (saved?.topic === topic.value && Array.isArray(saved.answers)) {
      for (const [n, answer] of saved.answers.entries()) {
        if (!questions[n] || ![...questions[n].querySelectorAll("input")].some((input) => input.value === answer)) break;
        answers.push(answer);
      }
      index = Math.max(0, Math.min(answers.length, Number.isInteger(saved.index) ? saved.index : 0));
      draft = typeof saved.draft === "string" ? saved.draft : null;
    }
    if (index === questions.length) showResult(focusHeading);
    else showQuestion(focusHeading);
    saveRun();
  }

  form.addEventListener("change", (event) => {
    if (event.target.matches('input[type="radio"]:checked')) {
      draft = event.target.value;
      saveRun();
    }
  });

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (submit.hidden || form.hidden) return;
    const question = questions[index];
    const selected = question.querySelector("input:checked");
    if (!selected) {
      feedback.textContent = chinese ? "先选一个答案。" : "Choose an answer first.";
      return;
    }
    answers[index] = selected.value;
    draft = null;
    showAnswer(question, true);
    saveRun();
  });

  next.addEventListener("click", () => {
    if (next.hidden || answers[index] === undefined) return;
    index++;
    if (index === questions.length) showResult(true);
    else showQuestion(true);
    saveRun();
  });

  finish.querySelector("button").addEventListener("click", () => start(null, true));
  topic.addEventListener("change", () => {
    saveLocal(topicKey, topic.value);
    start(null);
  });
  let saved = null;
  try { saved = JSON.parse(sessionStorage.getItem(runKey)); } catch {}
  const preferred = saved?.topic || loadLocal(topicKey);
  if ([...topic.options].some((option) => option.value === preferred)) topic.value = preferred;
  start(saved);
}

const alternate = document.querySelector(".lang a:not([aria-current])");
if (alternate) {
  const syncLanguageLink = () => {
    const dest = new URL(alternate.href);
    dest.search = location.search;
    dest.hash = location.hash;
    alternate.href = dest.href;
  };
  syncLanguageLink();
  window.addEventListener("hashchange", syncLanguageLink);
}

const comparison = document.querySelector("[data-compare]");
if (comparison) {
  const panels = [...comparison.querySelectorAll("[data-side]")];
  const viewButtons = [...comparison.querySelectorAll("[data-angles] button")];
  const selects = panels.map((panel) => panel.querySelector("select"));
  const status = comparison.querySelector("[data-compare-status]");
  let view = 1;

  function renderComparison() {
    const params = new URLSearchParams(location.search);
    for (const panel of panels) {
      const select = panel.querySelector("select");
      const coat = select.selectedOptions[0];
      const crop = panel.querySelector(".crop");
      const image = crop.querySelector("img");
      crop.dataset.view = view;
      image.src = coat.dataset.src + "-" + view + ".webp";
      image.alt = coat.textContent + " · " + viewButtons[view].textContent;
      panel.querySelector("[data-detail]").textContent = JSON.parse(coat.dataset.angles)[view];
      panel.querySelector("figcaption a").href = "coat-" + coat.value + ".html";
      params.set(panel.dataset.side,coat.value);
    }
    const same = selects[0].value === selects[1].value;
    status.textContent = same
      ? (chinese ? "两侧选了同一种花色。可换一个来比较。" : "Both sides show the same coat. Choose another to compare.")
      : (chinese ? "以下均为观察插画" : "All images below are illustrations.");
    for (const button of comparison.querySelectorAll("[data-pair]")) {
      button.setAttribute("aria-pressed", button.dataset.pair === selects.map((select) => select.value).join(" "));
    }
    for (const button of viewButtons) button.setAttribute("aria-pressed", Number(button.value) === view);
    params.set("view",String(view));
    try {
      history.replaceState(null,"",location.pathname+"?"+params+location.hash);
    } catch {}
    // The language switch should carry the chosen pair and angle.
    if (alternate) {
      const dest = new URL(alternate.href);
      dest.search = params.toString();
      alternate.href = dest.href;
    }
  }

  const initial = new URLSearchParams(location.search);
  const initialView = initial.get("view");
  if (["0","1","2"].includes(initialView)) view = Number(initialView);
  for (const panel of panels) {
    const select = panel.querySelector("select");
    const requested = initial.get(panel.dataset.side);
    if ([...select.options].some((option) => option.value === requested)) select.value = requested;
    select.addEventListener("change",renderComparison);
  }
  comparison.querySelector("[data-angles]").addEventListener("click",(event) => {
    const button = event.target.closest("button");
    if (button) {
      view = Number(button.value);
      renderComparison();
    }
  });
  comparison.querySelector("[data-pairs]").addEventListener("click", (event) => {
    const button = event.target.closest("[data-pair]");
    if (!button) return;
    const [left, right] = button.dataset.pair.split(" ");
    selects[0].value = left;
    selects[1].value = right;
    view = Number(button.dataset.angle);
    renderComparison();
  });
  comparison.querySelector("[data-swap]").addEventListener("click", () => {
    [selects[0].value, selects[1].value] = [selects[1].value, selects[0].value];
    renderComparison();
  });
  renderComparison();
}

function loadLocal(key) {
  try { return JSON.parse(localStorage.getItem(key)); } catch { return null; }
}

function saveLocal(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
    return true;
  } catch { return false; }
}

const record = document.querySelector("[data-record]");
if (record) {
  const key = "glider-club-first-week-v1";
  const entries = [...record.querySelectorAll("input[name], textarea[name]")];
  const status = record.querySelector("[data-record-status]");
  const stored = loadLocal(key) || {};
  for (const field of entries) {
    if (typeof stored[field.name] === "string") field.value = stored[field.name];
  }

  function updatePrintValues() {
    for (const field of entries) field.nextElementSibling.textContent = field.value;
  }

  function saveRecord() {
    updatePrintValues();
    return saveLocal(key, Object.fromEntries(entries.filter((field) => field.value).map((field) => [field.name, field.value])));
  }

  updatePrintValues();
  record.addEventListener("submit", (event) => event.preventDefault());
  record.addEventListener("input", () => {
    status.textContent = saveRecord()
      ? (chinese ? "记录已保存在当前浏览器。" : "Record saved in this browser.")
      : (chinese ? "此浏览器无法保存。你仍可以打印本页。" : "This browser could not save. You can still print this page.");
  });
  record.querySelector("[data-record-clear]").addEventListener("click", () => {
    if (!entries.some((field) => field.value)) return;
    if (!window.confirm(chinese ? "清空这份七天记录？" : "Clear this seven-day record?")) return;
    record.reset();
    status.textContent = saveRecord()
      ? (chinese ? "记录已清空。" : "Record cleared.")
      : (chinese ? "当前页面已清空，浏览器未能更新本地存储。" : "This page was cleared, but browser storage could not be updated.");
  });
  const copyPanel = record.querySelector("[data-copy-fallback]");
  record.querySelector("[data-record-copy]").addEventListener("click", async () => {
    if (!entries.some((field) => field.value.trim())) {
      copyPanel.hidden = true;
      status.textContent = chinese ? "请先填写至少一项再复制。" : "Enter at least one note before copying.";
      return;
    }
    const text = [record.querySelector("h1").textContent];
    let lastDay = "";
    for (const field of entries) {
      if (!field.value.trim()) continue;
      const row = field.closest("tr");
      const day = row?.querySelector("th").textContent || "";
      const label = row ? field.labels[0].textContent : field.closest("label").firstChild.textContent;
      if (day && day !== lastDay) {
        text.push("", day);
        lastDay = day;
      }
      text.push(label + " — " + field.value);
    }
    const summary = text.join("\n");
    try {
      await navigator.clipboard.writeText(summary);
      copyPanel.hidden = true;
      status.textContent = chinese ? "已复制文字摘要。" : "Text summary copied.";
    } catch {
      copyPanel.hidden = false;
      const field = copyPanel.querySelector("textarea");
      field.value = summary;
      field.focus();
      field.select();
      status.textContent = chinese ? "请复制已选中的文字。" : "Copy the selected text.";
    }
  });
  window.addEventListener("beforeprint", updatePrintValues);
}

const careNav = document.querySelector("[data-care-nav]");
if (careNav) {
  const links = [...careNav.querySelectorAll('a[href^="#"]')];
  const chapters = links.map((link) => document.getElementById(link.hash.slice(1))).filter(Boolean);
  let pending = false;
  function setCurrentChapter() {
    const start = window.innerHeight * .3;
    let active = chapters[0];
    for (const chapter of chapters) {
      if (chapter.getBoundingClientRect().top <= start) active = chapter;
    }
    for (const link of links) {
      if (link.hash === "#" + active.id) link.setAttribute("aria-current", "location");
      else link.removeAttribute("aria-current");
    }
    pending = false;
  }
  setCurrentChapter();
  window.addEventListener("scroll", () => {
    if (pending) return;
    pending = true;
    requestAnimationFrame(setCurrentChapter);
  }, {passive:true});
}

const printButton = document.querySelector("[data-print]");
if (printButton) printButton.addEventListener("click", () => window.print());
