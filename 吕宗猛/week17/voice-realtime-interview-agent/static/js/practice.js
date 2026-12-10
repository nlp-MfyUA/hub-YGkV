"use strict";

(() => {
  const node = (...args) => window.InterviewDom.makeNode(...args);

  function weakQuestions(report) {
    return (report?.question_results || []).flatMap((q, index) =>
      ["partial", "unanswered", "insufficient_evidence"].includes(q.status) || (q.score != null && q.score < 60) ? [index + 1] : []);
  }

  function drillControls(report, onDrill, showError) {
    const area = node("details", "drill-controls");
    area.appendChild(node("summary", "", "定向加练"));
    const weak = weakQuestions(report);
    for (const [index, item] of (report?.question_results || []).entries()) {
      const label = node("label", "inline-check");
      const check = document.createElement("input");
      check.type = "checkbox";
      check.checked = weak.includes(index + 1);
      check.value = index + 1;
      label.append(check, document.createTextNode(" Q" + (index + 1) + " " + item.question));
      area.appendChild(label);
    }
    const start = node("button", "secondary-btn", "练习所选题目");
    start.type = "button";
    start.onclick = async () => {
      const ids = Array.from(area.querySelectorAll("input:checked"), el => Number(el.value));
      if (!ids.length) return showError("请至少选择一道题");
      start.disabled = true;
      try { await onDrill(ids); } catch (err) { showError(err.message); }
      finally { start.disabled = false; }
    };
    area.appendChild(start);
    return area;
  }

  function renderTrend(area, items) {
    if (items.length < 2) return;
    area.appendChild(node("h4", "", "同岗位练习趋势"));
    const labels = ["综合分", "岗位匹配度", "专业能力", "项目事实证据", "回答结构", "表达清晰度"];
    const colors = ["#215544", "#977129", "#386cad", "#934c72", "#447d7d", "#6a599c"];
    const table = node("table", "trend-values");
    const head = table.createTHead().insertRow();
    ["场次", ...labels].forEach(label => head.appendChild(node("th", "", label)));
    const body = table.createTBody();
    const svgEl = tag => document.createElementNS("http://www.w3.org/2000/svg", tag);
    const svg = svgEl("svg");
    svg.setAttribute("viewBox", "0 0 360 120");
    svg.setAttribute("aria-label", "按场次排列的综合分和五个维度趋势，详细数据见下表");
    svg.setAttribute("role", "img");
    labels.forEach((label, j) => {
      let path = "", move = true;
      items.forEach((row, i) => {
        const score = j ? row.dimensions[label] : row.overall_score;
        if (score == null) { move = true; return; }
        const x = 8 + 344 * i / (items.length - 1), y = 112 - 104 * score / 100;
        path += (move ? "M" : "L") + x + " " + y + " ";
        move = false;
        const point = svgEl("circle");
        point.setAttribute("cx", x); point.setAttribute("cy", y); point.setAttribute("r", 2.5);
        point.setAttribute("fill", colors[j]);
        svg.appendChild(point);
      });
      const line = svgEl("path");
      line.setAttribute("d", path); line.setAttribute("fill", "none"); line.setAttribute("stroke", colors[j]);
      line.setAttribute("stroke-width", "2");
      svg.appendChild(line);
      head.children[j + 1].style.color = colors[j];
    });
    items.forEach((row, i) => {
      const tr = body.insertRow();
      const date = new Date(row.date).toLocaleDateString("zh-CN");
      [String(i + 1) + " · " + date, row.overall_score, ...labels.slice(1).map(k => row.dimensions[k])].forEach(v => {
        tr.insertCell().textContent = v ?? "—";
      });
    });
    area.append(svg, table);
  }

  window.InterviewPractice = {drillControls, renderTrend};
})();
