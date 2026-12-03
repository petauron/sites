(function () {
  var tabs = document.querySelectorAll("[data-typology]");
  var works = document.querySelectorAll("[data-kind]");
  if (!tabs.length || !works.length) return;
  tabs.forEach(function (tab) {
    tab.addEventListener("click", function () {
      var kind = tab.getAttribute("data-typology");
      tabs.forEach(function (item) {
        item.setAttribute("aria-pressed", item === tab ? "true" : "false");
      });
      works.forEach(function (work) {
        var visible = kind === "all" || work.getAttribute("data-kind") === kind;
        work.classList.toggle("hidden", !visible);
      });
    });
  });
})();
