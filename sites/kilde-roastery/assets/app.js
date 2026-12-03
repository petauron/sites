(function () {
  var doseInput = document.getElementById("dose");
  var methodSelect = document.getElementById("method");
  var waterOut = document.getElementById("water-out");
  var bloomOut = document.getElementById("bloom-out");
  var timeOut = document.getElementById("time-out");
  if (!doseInput || !methodSelect || !waterOut || !bloomOut || !timeOut) return;
  var recipes = {
    v60: { ratio: 16, bloom: 2.5, time: "2:45 – 3:05" },
    kalita: { ratio: 15.5, bloom: 2.2, time: "2:50 – 3:15" },
    espresso: { ratio: 2.2, bloom: 0, time: "0:27 – 0:31" }
  };
  function update() {
    var dose = Math.max(8, Math.min(60, Number(doseInput.value) || 15));
    var spec = recipes[methodSelect.value] || recipes.v60;
    waterOut.textContent = Math.round(dose * spec.ratio) + " g";
    bloomOut.textContent = spec.bloom > 0 ? Math.round(dose * spec.bloom) + " g / 40s" : "—";
    timeOut.textContent = spec.time;
  }
  doseInput.addEventListener("input", update);
  methodSelect.addEventListener("change", update);
  update();
})();
