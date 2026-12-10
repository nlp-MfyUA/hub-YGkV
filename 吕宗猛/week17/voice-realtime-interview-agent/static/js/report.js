"use strict";

(() => {
  const makeNode = (...args) => window.InterviewDom.makeNode(...args);

  function appendEvaluationList(parent, heading, items) {
    if (!items || !items.length) return;
    const section = makeNode("section", "evaluation-section");
    section.appendChild(makeNode("h3", "", heading));
    const list = makeNode("ul", "evaluation-list");
    items.forEach(item => list.appendChild(makeNode("li", "", item)));
    section.appendChild(list);
    parent.appendChild(section);
  }

  const statusLabels = {
    answered: "已回答", partial: "部分回答", unanswered: "已提问未回答",
    not_asked: "未提问", insufficient_evidence: "证据不足", unknown: "状态待确认",
  };

  function renderAdvice(parent, advice) {
    parent.replaceChildren(makeNode("h3", "", "岗位备战建议"), makeNode("p", "", advice.executive_summary));
    const priority = {high: "高", medium: "中", low: "低"};
    appendEvaluationList(parent, "岗位缺口", advice.role_gaps.map(g => "【" + priority[g.priority] + "】" + g.jd_requirement + " · " + g.current_gap));
    appendEvaluationList(parent, "表现亮点", advice.strengths);
    appendEvaluationList(parent, "改进方向", advice.improvements);
    for (const q of advice.question_coaching) {
      const row = makeNode("details", "question-result");
      row.append(makeNode("summary", "", "Q" + q.question_index + " 作答辅导"), makeNode("blockquote", "", q.evidence_quote));
      appendEvaluationList(row, "亮点", q.strengths);
      appendEvaluationList(row, "待补充", q.missing_points);
      row.appendChild(makeNode("p", "", q.better_answer_framework));
      parent.appendChild(row);
    }
    const periods = {short_term_1_3d: "1–3 天", mid_term: "中期", resume_warning: "简历深挖"};
    appendEvaluationList(parent, "行动清单", advice.action_plan.map(a => periods[a.horizon] + " · " + a.title + "：" + a.action));
    appendEvaluationList(parent, "表达建议", advice.communication_habits);
    parent.appendChild(makeNode("p", "report-caveat", advice.caveat));
  }

  async function loadAdvice(panel, sid, postJSON) {
    const area = makeNode("div", "advice-content", "正在结合岗位与本场评分生成建议…");
    const retry = makeNode("button", "secondary-btn", "重新生成建议");
    retry.type = "button";
    panel.append(area, retry);
    async function load(force) {
      retry.disabled = true;
      try {
        const result = await postJSON("/api/advice", {session_id: sid, force});
        if (result.advice) renderAdvice(area, result.advice);
        else area.textContent = result.notice || "岗位建议暂不可用";
      } catch (err) { area.textContent = "建议生成失败：" + err.message; }
      finally { retry.disabled = false; }
    }
    retry.onclick = () => load(true);
    await load(false);
  }

  function attachActions(panel, {sid, report, apiBase, onDrill}) {
    const url = apiBase + "/api/history/" + encodeURIComponent(sid) + "/file?name=summary.md";
    const download = makeNode("a", "secondary-btn", "下载完整复盘");
    download.href = url;
    download.download = "summary.md";
    const copy = makeNode("button", "secondary-btn", "复制复盘");
    copy.type = "button";
    copy.onclick = async () => {
      try {
        const response = await fetch(url);
        if (!response.ok) throw new Error();
        await navigator.clipboard.writeText(await response.text());
        copy.textContent = "已复制";
      } catch (_) { copy.textContent = "复制失败，请使用下载"; }
    };
    panel.append(download, copy);
    if (report.question_results?.length) {
      const note = makeNode("p", "jev-meta");
      panel.append(window.InterviewPractice.drillControls(report, onDrill, message => { note.textContent = message; }), note);
    }
  }

  function render(report, elements) {
    const root = makeNode("div", "final-report");
    const score = makeNode("div", "final-score");
    score.append(makeNode("strong", "", String(report.overall_score ?? "—")), makeNode("span", "", "/ 100 五维加权分"));
    if (!report.insufficient_interview) root.append(score);
    if (report.jev?.available) {
      const confidence = report.jev.scores?.overall?.confidence || 0;
      const partial = report.jev.partial ? " · 部分状态或评分项暂不可用" : "";
      root.appendChild(makeNode("p", "jev-meta", `JEV ${report.jev.model || "模型"} · 置信度 ${Math.round(confidence * 100)}%${partial}`));
    } else {
      root.appendChild(makeNode("p", "jev-meta warning", report.notice || report.jev?.error || "JEV 未返回评分，题目状态待确认"));
    }
    const modelOverallScore = report.model_overall_score ?? report.jev?.scores?.overall?.score;
    if (modelOverallScore != null) {
      const delta = report.overall_score == null ? "" : `；与五维加权分相差 ${Math.abs(Number(report.overall_score) - Number(modelOverallScore)).toFixed(1)} 分`;
      root.appendChild(makeNode("p", "jev-meta", `五维加权分按各维度等权计算；JEV 独立综合评分 ${modelOverallScore} 分，用于交叉验证${delta}。`));
    }
    if (report.summary) root.appendChild(makeNode("p", "report-summary", report.summary));
    appendEvaluationList(root, "表现亮点", report.strengths || []);
    appendEvaluationList(root, "提升建议", report.improvements || []);

    const dimensions = report.dimension_scores || [];
    if (dimensions.length) {
      const section = makeNode("section", "evaluation-section");
      section.appendChild(makeNode("h3", "", "能力维度"));
      dimensions.forEach(item => {
        const row = makeNode("div", "dimension-row");
        const label = makeNode("div", "dimension-label");
        label.append(makeNode("strong", "", item.dimension || "能力"), makeNode("span", "", String(item.score ?? "—")));
        const meter = makeNode("div", "dimension-meter");
        const fill = makeNode("i", "");
        fill.style.width = Math.max(0, Math.min(100, Number(item.score) || 0)) + "%";
        meter.appendChild(fill);
        row.append(label, meter);
        if (item.comment) row.appendChild(makeNode("p", "dimension-comment", item.comment));
        section.appendChild(row);
      });
      root.appendChild(section);
    }

    const results = report.question_results || [];
    if (results.length) {
      const section = makeNode("section", "evaluation-section question-results");
      section.appendChild(makeNode("h3", "", "逐题复盘"));
      results.forEach((item, index) => {
        const row = makeNode("article", "question-result");
        const category = item.category === "technical" ? "技术" : (item.category === "non_technical" ? "非技术" : "面试题");
        const statusLabel = statusLabels[item.status] || "状态待确认";
        row.append(
          makeNode("strong", "", `Q${index + 1} · ${category} · ${statusLabel} · ${item.score ?? "—"} 分`),
          makeNode("p", "", item.question || ""),
        );
        if (item.focus || item.expected_points?.length) {
          const reference = makeNode("details", "reference-points");
          reference.append(makeNode("summary", "", "参考要点对照"), makeNode("p", "", item.focus || ""));
          appendEvaluationList(reference, "回答要点", item.expected_points || []);
          row.appendChild(reference);
        }
        if (item.answer_summary) row.appendChild(makeNode("p", "result-answer", item.answer_summary));
        if (item.evidence) row.appendChild(makeNode("blockquote", "evaluation-evidence", "“" + item.evidence + "”"));
        if (item.missing_points?.length) row.appendChild(makeNode("p", "result-missing", "可补充：" + item.missing_points.join("、")));
        section.appendChild(row);
      });
      root.appendChild(section);
    }
    if (report.recommendation) root.appendChild(makeNode("p", "report-recommendation", report.recommendation));
    root.appendChild(makeNode("p", "report-caveat", "评价仅基于本次转写证据，用于练习复盘。"));
    elements.evaluationContent.replaceChildren(root);
    elements.evaluationStatus.textContent = "面试后报告已生成";
  }

  window.InterviewReport = { render, statusLabels, renderAdvice, loadAdvice, attachActions };
})();
