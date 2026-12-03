(function () {
  var buttons = document.querySelectorAll("[data-filter]");
  var cards = document.querySelectorAll("[data-season]");
  if (!buttons.length || !cards.length) return;
  buttons.forEach(function (button) {
    button.addEventListener("click", function () {
      var target = button.getAttribute("data-filter");
      buttons.forEach(function (item) {
        item.setAttribute("aria-pressed", item === button ? "true" : "false");
      });
      cards.forEach(function (card) {
        var match = target === "all" || card.getAttribute("data-season") === target;
        card.classList.toggle("hidden", !match);
      });
    });
  });
})();
