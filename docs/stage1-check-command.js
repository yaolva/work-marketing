// Copy this ENTIRE file and paste into the browser console (F12 -> Console),
// then press Enter. Prints PASS/FAIL lines for the Stage 1 checklist.
(function(){
  // Снимок читается из консоли страницы: сначала window.__bitrixCardSnapshot,
  // затем копия в localStorage (ключ bitrix-card-fill:last-snapshot).
  var s = window.__bitrixCardSnapshot || null;
  if (!s) { try { s = JSON.parse(window.localStorage.getItem('bitrix-card-fill:last-snapshot') || 'null'); } catch (e) { s = null; } }
  if (!s || !s.fields) { console.log("FAIL — снимок не найден: сначала открой страницу карточки и дай скрипту отработать"); return; }
  function byId(id){ for (var i=0;i<s.fields.length;i++){ if (s.fields[i].field_id===id) return s.fields[i]; } return null; }
  var art = null;
  for (var j=0;j<s.fields.length;j++){ if (/артикул/i.test(s.fields[j].label||"")) { art = s.fields[j]; break; } }
  var prop33 = byId("PROP[33][]");
  var checks = [
    ["card_id 286506", s.card_id === "286506"],
    ["iblock_id 3", String(s.iblock_id) === "3"],
    ["NAME locked", !!(byId("NAME") && byId("NAME").locked)],
    ["CODE locked", !!(byId("CODE") && byId("CODE").locked)],
    ["Артикул locked", !!(art && art.locked)],
    ["DETAIL_PICTURE есть", !!byId("DETAIL_PICTURE")],
    ["PREVIEW_PICTURE есть", !!byId("PREVIEW_PICTURE")],
    ["PROP[33] вариантов >= 8", !!(prop33 && prop33.options && prop33.options.length >= 8)],
    ["нет --NAME-- в field_id", !s.fields.some(function(f){ return (f.field_id||"").indexOf("--NAME--") !== -1; })],
    ["нет #IND# в field_id", !s.fields.some(function(f){ return (f.field_id||"").indexOf("#IND#") !== -1; })]
  ];
  var fails = 0;
  checks.forEach(function(c){ console.log((c[1] ? "PASS" : "FAIL") + " — " + c[0]); if (!c[1]) fails++; });
  console.log(fails === 0 ? "ИТОГ: все проверки пройдены" : "ИТОГ: есть провалы: " + fails);
})();
