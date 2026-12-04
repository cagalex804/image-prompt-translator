"use strict";

const form = document.querySelector("#translate-form");
const source = document.querySelector("#source");
const notes = document.querySelector("#notes");
const translationStyle = document.querySelector("#translation-style");
const styleHint = document.querySelector("#style-hint");
const result = document.querySelector("#result");
const translate = document.querySelector("#translate");
const translateWithTags = document.querySelector("#translate-with-tags");
const translateStatus = document.querySelector("#translate-status");
const resultStatus = document.querySelector("#result-status");
const copyStatus = document.querySelector("#copy-status");
const shortcut = document.querySelector("#shortcut");
const interpretation = document.querySelector("#interpretation");
const interpretationNotes = document.querySelector("#interpretation-notes");
const canvasResult = document.querySelector("#canvas-result");
const canvasValue = document.querySelector("#canvas-value");
const tagResults = document.querySelector("#tag-results");
const lookup = document.querySelector("#lookup");
const lookupSummary = document.querySelector("#lookup-summary");
const lookupNote = document.querySelector("#lookup-note");
const lookupList = document.querySelector("#lookup-list");
const lookupKinds = {
  entity: "实体", attribute: "属性或状态", relation: "关系", character: "角色",
  composition: "构图", parameter: "参数", count: "人数",
};
const retrievalLabels = { exact: "词典命中", combination: "组合命中", source: "原文命中" };
const canvasOrientations = { portrait: "竖幅", landscape: "横幅", square: "方形" };
const coverageLabels = {
  selected: "已加入标签", format: "已列为画幅要求", english_only: "保留在英文", unresolved: "待核对",
  covered: "由其他已选标签覆盖", lookup_miss: "词库未命中", not_selected: "有候选，未采用",
};
const supplementalLookupLabels = { source: "自动补查", merged: "已补查" };
const tagFields = [
  {
    polarity: "positive",
    group: document.querySelector("#positive-tags"),
    field: document.querySelector("#positive-tag-text"),
  },
  {
    polarity: "negative",
    group: document.querySelector("#negative-tags"),
    field: document.querySelector("#negative-tag-text"),
  },
];

let pendingMode = null;
let translatedRequest = null;
let requestFailed = false;

if (/Mac/i.test(navigator.platform)) {
  shortcut.querySelector("kbd").textContent = "⌘";
}

function currentInput() {
  return { source: source.value.trim(), notes: notes.value.trim(), style: translationStyle.value };
}

function showStatus(message, state = "") {
  translateStatus.textContent = message;
  translateStatus.dataset.state = state;
}

function updateResultStatus() {
  let message = "";
  const input = currentInput();
  if (translatedRequest) {
    const previousMode = translatedRequest.mode === "assisted" ? "翻译并找标签" : "翻译";
    if (input.source !== translatedRequest.source || input.notes !== translatedRequest.notes) {
      message = `输入已更改，当前显示上次「${previousMode}」的结果。`;
    } else if (input.style !== translatedRequest.style) {
      const previousStyle = translatedRequest.style === "interpret" ? "理解翻译" : "忠实翻译";
      message = `翻译方式已更改，当前显示上次「${previousStyle}」的结果。`;
    } else if (pendingMode && pendingMode !== translatedRequest.mode) {
      message = `正在处理，当前显示上次「${previousMode}」的结果。`;
    } else if (requestFailed) {
      message = `本次请求失败，当前显示上次「${previousMode}」的结果。`;
    }
  }
  resultStatus.textContent = message;
}

function stringList(value) {
  return Array.isArray(value) ? value.filter((item) => typeof item === "string" && item.trim()) : [];
}

function element(tag, className, value) {
  const node = document.createElement(tag);
  node.className = className;
  if (value) node.textContent = value;
  return node;
}

function renderTags(tags) {
  for (const { polarity, group, field } of tagFields) {
    field.value = stringList(tags?.[polarity]).join(", ");
    group.hidden = !field.value;
  }
  tagResults.hidden = tagFields.every(({ group }) => group.hidden);
}

function renderInterpretation(notes) {
  const items = stringList(notes).map((note) => element("li", "interpretation-note", note.trim()));
  interpretationNotes.replaceChildren(...items);
  interpretation.hidden = !items.length;
}

function renderCanvas(canvas) {
  const rawRatio = typeof canvas?.aspect_ratio === "string" ? canvas.aspect_ratio.trim() : "";
  const ratio = /^[1-9]\d{0,5}:[1-9]\d{0,5}$/.test(rawRatio) ? rawRatio : "";
  const orientation = Object.hasOwn(canvasOrientations, canvas?.orientation) ? canvasOrientations[canvas.orientation] : "";
  const label = [ratio && `${canvas.approximate === true ? "约 " : ""}${ratio}`, orientation].filter(Boolean).join(" · ");
  canvasValue.textContent = label;
  canvasResult.hidden = !label;
}

function renderCandidate(candidate, selected, reason) {
  const item = element("li", "lookup-candidate");
  const heading = element("div", "lookup-candidate-heading");
  const tag = element("code", "lookup-tag", candidate.tag);
  tag.lang = "en";
  heading.append(tag);
  if (candidate.chinese) heading.append(element("span", "lookup-chinese", candidate.chinese));
  if (selected !== null) {
    heading.append(element("span", selected ? "lookup-selected" : "lookup-unselected", selected ? "已选用" : "未选用"));
  }
  item.append(heading);
  if (candidate.definition) {
    item.append(element("p", "lookup-description", candidate.definition));
  }
  if (typeof candidate.usage === "string" && candidate.usage.trim()) {
    item.append(element("p", "lookup-meta", `词条用法：${candidate.usage}`));
  }
  const matched = stringList(candidate.matched);
  if (matched.length) {
    const matchLabel = Object.hasOwn(retrievalLabels, candidate.retrieval) ? retrievalLabels[candidate.retrieval] : "命中词";
    item.append(element("p", "lookup-meta", `${matchLabel}：${matched.join("、")}`));
  }
  if (selected === false && typeof reason === "string" && reason.trim()) {
    item.append(element("p", "lookup-meta", reason));
  }
  return item;
}

function renderCoverage(entry) {
  const status = Object.hasOwn(coverageLabels, entry.coverage) ? coverageLabels[entry.coverage] : "";
  const reason = typeof entry.coverage_reason === "string" ? entry.coverage_reason.trim() : "";
  if (!status && !reason) return null;
  const row = element("p", "lookup-coverage");
  if (status) {
    const badge = element("span", "lookup-coverage-label", status);
    badge.dataset.state = entry.coverage;
    row.append(badge);
  }
  if (reason) row.append(element("span", "lookup-meta", reason));
  return row;
}

function renderLookup(entries, mode, diagnostics) {
  const concepts = Array.isArray(entries)
    ? entries.filter((entry) => typeof entry?.concept === "string" && entry.concept.trim())
    : [];
  const counts = [diagnostics?.extracted_groups, diagnostics?.source_groups,
    diagnostics?.hit_groups, diagnostics?.selected_groups];
  const hasDiagnostics = mode === "assisted" && counts.every((count) => Number.isInteger(count) && count >= 0);

  lookup.hidden = !concepts.length && !hasDiagnostics;
  lookup.open = false;
  const unresolved = concepts.filter((entry) => entry.priority === "required" && entry.coverage === "unresolved").length;
  const summary = ["查词依据"];
  if (hasDiagnostics) {
    const [extracted, supplemental, hits, selected] = counts;
    const received = diagnostics.received_groups;
    const extraction = Number.isInteger(received) && received >= 0 && received !== extracted
      ? `拆出 ${received} 项（可用 ${extracted} 项）`
      : `拆出 ${extracted} 项`;
    summary.push(extraction, `补查 ${supplemental} 项`, `命中 ${hits} 项`, `采用 ${selected} 项`);
  } else if (concepts.length) {
    summary.push(`${concepts.length} 项`);
  }
  if (unresolved) summary.push(`${unresolved} 项约束待核对`);
  lookupSummary.textContent = summary.join(" · ");
  if (mode === "assisted") {
    lookupNote.textContent = !concepts.length ? "本次没有拆出可检索的画面要素。" : "查到的词条会标明是否加入上方的标签。";
  } else {
    lookupNote.textContent = "词典命中的候选词条可用于核对译文。";
  }
  lookupList.replaceChildren();

  for (const entry of concepts) {
    const candidateList = Array.isArray(entry.candidates)
      ? entry.candidates.filter((candidate) => typeof candidate?.tag === "string" && candidate.tag.trim())
      : [];
    const selected = mode === "assisted" ? new Set(stringList(entry.selected)) : null;
    const concept = element("li", "lookup-concept");
    const heading = element("h3", "lookup-concept-heading", entry.concept);
    if (entry.priority === "required") {
      heading.append(element("span", "lookup-priority", "硬性约束"));
    }
    if (Object.hasOwn(lookupKinds, entry.kind)) {
      heading.append(element("span", "lookup-kind", lookupKinds[entry.kind]));
    }
    if (Object.hasOwn(supplementalLookupLabels, entry.origin)) {
      heading.append(element("span", "lookup-kind", supplementalLookupLabels[entry.origin]));
    }
    if (entry.polarity === "negative") {
      heading.append(element("span", "lookup-polarity", entry.scope === "local" ? "局部排除" : "负向"));
    }
    concept.append(heading);
    const coverage = renderCoverage(entry);
    if (coverage) concept.append(coverage);
    if (typeof entry.evidence === "string" && entry.evidence.trim() && entry.evidence.trim() !== entry.concept.trim()) {
      concept.append(element("p", "lookup-meta", `原文：${entry.evidence}`));
    }
    const queries = stringList(entry.queries);
    if (queries.length) {
      concept.append(element("p", "lookup-meta", `检索词：${queries.join("、")}`));
    }
    if (candidateList.length) {
      const candidates = element("ul", "lookup-candidates");
      for (const candidate of candidateList) {
        const reason = entry.rejected && Object.hasOwn(entry.rejected, candidate.tag) ? entry.rejected[candidate.tag] : null;
        candidates.append(renderCandidate(candidate, selected ? selected.has(candidate.tag) : null, reason));
      }
      concept.append(candidates);
    } else if (entry.coverage !== "format" && entry.coverage !== "lookup_miss") {
      concept.append(element("p", "lookup-meta", "词库未命中。"));
    }
    lookupList.append(concept);
  }
}

function connectCopy(button, field, label) {
  let timer;

  function reset() {
    window.clearTimeout(timer);
    button.textContent = "复制";
    button.disabled = !field.value;
  }

  button.addEventListener("click", async () => {
    const value = field.value;
    if (!value) return;
    window.clearTimeout(timer);
    copyStatus.textContent = "";

    try {
      await navigator.clipboard.writeText(value);
      if (field.value !== value) return;
      button.textContent = "已复制";
      copyStatus.textContent = `已复制${label}。`;
    } catch {
      if (field.value !== value) return;
      field.focus();
      field.select();
      button.textContent = "已选中";
      copyStatus.textContent = `已选中${label}，请使用系统复制。`;
    }
    timer = window.setTimeout(reset, 2500);
  });

  return reset;
}

const resetCopy = connectCopy(document.querySelector("#copy"), result, "英文译文");
const resetPositiveCopy = connectCopy(document.querySelector("#copy-positive"), tagFields[0].field, "正向标签");
const resetNegativeCopy = connectCopy(document.querySelector("#copy-negative"), tagFields[1].field, "负向标签");

form.addEventListener("input", () => {
  if (!pendingMode) showStatus("");
  updateResultStatus();
});

translationStyle.addEventListener("change", () => {
  styleHint.textContent = translationStyle.value === "interpret"
    ? "理顺语病和指代，保留画面要求。"
    : "保留原文的细节和表达。";
  updateResultStatus();
});

form.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.isComposing || !(event.ctrlKey || event.metaKey)) return;
  event.preventDefault();
  if (!pendingMode) form.requestSubmit(translate);
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (pendingMode) return;

  const input = currentInput();
  if (!input.source) {
    showStatus("请输入中文原文。", "error");
    source.focus();
    return;
  }

  const assisted = event.submitter === translateWithTags;
  const mode = assisted ? "assisted" : "quick";
  const activeButton = assisted ? translateWithTags : translate;
  pendingMode = mode;
  requestFailed = false;
  translate.disabled = true;
  translateWithTags.disabled = true;
  activeButton.textContent = assisted ? "翻译和查找中…" : "翻译中…";
  showStatus(assisted ? "正在查词并生成译文和标签…" : "正在生成译文…");
  updateResultStatus();

  try {
    let response;
    try {
      response = await fetch("/api/translate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(assisted ? { ...input, mode } : input),
      });
    } catch {
      throw new Error("连接不上本地翻译服务，请确认启动窗口仍在运行。");
    }

    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      throw new Error(typeof payload?.error === "string" && payload.error
        ? payload.error
        : "翻译失败，请稍后重试。");
    }
    if (typeof payload?.translation !== "string" || !payload.translation.trim()) {
      throw new Error("翻译服务没有返回英文结果，请重试。");
    }
    if (assisted && (!Array.isArray(payload.tags?.positive) || !Array.isArray(payload.tags?.negative) || !Array.isArray(payload.lookup))) {
      throw new Error("当前页面连接的服务版本未提供标签结果，请重新打开翻译器。");
    }

    result.value = payload.translation.trim();
    renderInterpretation(payload.interpretation_notes);
    renderCanvas(payload.canvas);
    renderTags(assisted ? payload.tags : null);
    renderLookup(payload.lookup, mode, payload.tag_diagnostics);
    translatedRequest = { ...input, mode };
    resetCopy();
    resetPositiveCopy();
    resetNegativeCopy();
    copyStatus.textContent = "";
    showStatus(assisted && tagResults.hidden ? "翻译完成，本次没有选用标签。" : "翻译完成。");
  } catch (error) {
    requestFailed = true;
    showStatus(error.message, "error");
  } finally {
    pendingMode = null;
    translate.disabled = false;
    translateWithTags.disabled = false;
    translate.textContent = "翻译";
    translateWithTags.textContent = "翻译并找标签";
    updateResultStatus();
  }
});
