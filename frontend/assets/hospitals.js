"use strict";
const placesApi = window.DrRouter;
const snapshot = placesApi.loadResults();
const hospitalList = document.querySelector("#hospital-list");
const resultCount = document.querySelector("#result-count");
const mapNode = document.querySelector("#places-map");
const mapPanel = document.querySelector("#map-panel");
const markerStyles = { "병원": ["hospital", "병"], "약국": ["pharmacy", "약"], "응급실": ["er", "응"], "내 위치": ["me", "나"] };
const initial = placesApi.initialFilter(snapshot);  // 응급: 응급실 / 일반: 병원 + 지금 진료중 (0곳이면 풀어 줌)
let activeKind = initial.kind;
document.querySelector("#only-open").checked = initial.onlyOpen;
let map;
let markers;
let markersByItem = new Map();

function showMap(item) {
  const links = placesApi.mapLinks(item);
  if (!links) return;
  document.querySelector("#map-name").textContent = item.name;
  document.querySelector("#map-address").textContent = item.address || "주소 정보 없음";
  const external = document.querySelector("#external-map");
  external.href = links.external;
  external.hidden = false;
  if (map) { map.setView([item.lat, item.lng], 15); markersByItem.get(item)?.openPopup(); }
  mapPanel.scrollIntoView({ behavior: "smooth", block: "nearest" });
}
function renderMap(items, emptyMessage) {
  document.querySelector("#map-name").textContent = "의료기관 위치";
  document.querySelector("#map-address").textContent = "색상과 글자로 기관 종류를 구분합니다.";
  document.querySelector("#external-map").hidden = true;
  const placeholder = document.querySelector("#map-placeholder");
  document.querySelector(".map-legend").hidden = !items.length;
  document.querySelector(".map-foot").hidden = !items.length;
  document.querySelector("#map-status").hidden = !items.length;
  if (!items.length) {
    mapNode.hidden = true;
    placeholder.hidden = false;
    placeholder.textContent = emptyMessage;
    document.querySelector("#map-address").textContent = "";
    markers?.clearLayers();
    markersByItem.clear();
    return;
  }
  const points = items.filter(item => placesApi.mapLinks(item));
  const userPoint = snapshot?.position && placesApi.mapLinks(snapshot.position) ? snapshot.position : null;
  mapNode.hidden = !window.L || !(points.length || userPoint);
  placeholder.hidden = !mapNode.hidden;
  placeholder.textContent = window.L ? "표시할 좌표가 없습니다. 주소와 전화번호를 확인해 주세요." : "지도를 불러오지 못했습니다. 기관의 지도 보기 링크를 이용해 주세요.";
  if (mapNode.hidden) { markers?.clearLayers(); return; }
  if (!map) {
    map = L.map(mapNode, { scrollWheelZoom: false });
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
    }).on("tileerror", () => { document.querySelector("#map-status").textContent = "지도 배경을 불러오지 못했습니다. 주소 또는 큰 지도 링크를 확인해 주세요."; }).addTo(map);
    markers = L.featureGroup().addTo(map);
  }
  map.invalidateSize();
  markers.clearLayers();
  markersByItem = new Map();
  function addMarker(item, kind, label) {
    const [style, letter] = markerStyles[kind];
    const icon = L.divIcon({ className: `place-marker ${style}`, html: letter, iconSize: [44, 44], iconAnchor: [22, 22] });
    const marker = L.marker([item.lat, item.lng], { icon, title: label, alt: label });
    marker.bindPopup(placesApi.element("p", "", label));
    marker.addTo(markers);
    markersByItem.set(item, marker);
  }
  points.forEach(item => addMarker(item, placesApi.kindOf(item), `${placesApi.kindOf(item)} · ${item.name}`));
  if (userPoint) addMarker(userPoint, "내 위치", "내 위치 (조회 당시 GPS)");
  map.fitBounds(markers.getBounds(), { padding: [35, 35], maxZoom: 15 });
}
function render() {
  hospitalList.replaceChildren();
  const source = snapshot?.emergency ? placesApi.filterHospitals(snapshot.hospitals, "응급실").slice(0, 3) : snapshot?.hospitals || [];
  const onlyOpen = document.querySelector("#only-open").checked;
  const items = placesApi.filterHospitals(source, activeKind, onlyOpen);
  resultCount.textContent = `${items.length}곳`;
  document.querySelector("#filter-note").textContent = snapshot?.emergency
    ? "가까운 응급실을 보여줍니다. 병상이 꽉 찬 곳은 뒤로 보냅니다."
    : `${placesApi.filterLabel({ kind: activeKind, onlyOpen })}을 거리순으로 보여줍니다. 종류 필터와 '지금 진료중만 보기'로 범위를 바꿀 수 있습니다. 가까운 곳이 없으면 5 km 밖의 기관도 표시됩니다.`;
  const emptyMessage = !snapshot
    ? "AI 문진을 먼저 진행해 주세요."
    : source.length ? "선택한 조건에 맞는 의료기관이 없습니다. 필터를 바꿔 보세요."
    : snapshot.emergency ? "이번 응답에 응급실 정보가 없습니다. 목록을 기다리지 말고 119에 연락하세요."
    : "이번 응답에 의료기관이 없습니다. 위치나 지역을 지정하고 AI 문진을 이어가 주세요.";
  document.querySelector(".filters").hidden = !source.length;
  document.querySelector(".open-filter").hidden = !source.length || snapshot?.emergency === true;
  document.querySelectorAll(".result-note").forEach(note => { note.hidden = !source.length; });
  renderMap(items, emptyMessage);
  if (!items.length) {
    const empty = placesApi.element("div", "empty-state");
    empty.append(placesApi.element("p", "", emptyMessage));
    if (!snapshot) empty.append(placesApi.element("p", "note", "문진 결과는 이 탭에서 조회 후 30분 동안 확인할 수 있습니다."));
    if (!source.length && !snapshot?.emergency) {
      const chat = placesApi.element("a", "btn", snapshot ? "AI 문진 이어가기" : "AI 문진 시작하기");
      chat.href = "chat.html";
      empty.append(chat);
    }
    hospitalList.append(empty);
    return;
  }
  items.forEach(item => hospitalList.append(placesApi.placeCard(item, showMap)));
}

document.querySelectorAll("[data-kind]").forEach(button => {
  button.setAttribute("aria-pressed", String(button.dataset.kind === activeKind));
  if (snapshot?.emergency) button.disabled = button.dataset.kind !== "응급실";
  button.addEventListener("click", () => {
    activeKind = button.dataset.kind;
    document.querySelectorAll("[data-kind]").forEach(chip => chip.setAttribute("aria-pressed", String(chip === button)));
    render();
  });
});
document.querySelector("#only-open").addEventListener("change", render);

// 문진 탭에서 새 탭으로 열린 목록이면, '문진으로 돌아가기'는 이 탭을 닫고 원래 문진 탭으로 간다(대화가 그대로 남음).
// 직접 연 목록이거나 닫을 수 없으면 기존처럼 chat.html로 이동한다.
document.addEventListener("click", event => {
  const link = event.target.closest('a[href="chat.html"]');
  if (!link || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  let chatTab = null;
  try {
    if (window.opener && !window.opener.closed && window.opener.location.pathname.endsWith("/chat.html")) chatTab = window.opener;
  } catch { chatTab = null; }  // 다른 사이트로 이동한 탭이면 접근할 수 없다
  if (!chatTab) return;
  event.preventDefault();
  try { chatTab.focus(); } catch { /* 포커스를 못 옮겨도 닫기는 시도 */ }
  window.close();
  setTimeout(() => { if (!window.closed) location.href = "chat.html"; }, 300);
});
if (snapshot) {
  const depts = snapshot.departments.map(dept => dept.name).filter(Boolean).join(", ");
  document.querySelector("#search-context").textContent = `${snapshot.locationLabel || "검색 위치"}${depts ? " · 참고 진료과 후보: " + depts : ""}`;
  document.querySelector("#search-time").textContent = `${new Date(snapshot.savedAt).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit" })} 조회 · 상태는 조회 시점 기준이며 방문 전 전화로 확인해 주세요.`;
  document.querySelector("#emergency-result").hidden = !snapshot.emergency;
  if (snapshot.emergency) document.querySelector(".open-filter").hidden = true;
}
render();
