/* Keep checked columns in selection order for report previews and downloads. */
window.ColumnSelection = function () {
  var order = [];

  return {
    replace: function (keys) {
      order = keys.slice();
    },
    read: function (boxes) {
      var checked = Array.prototype.filter.call(boxes, function (box) { return box.checked; })
        .map(function (box) { return box.value; });
      order = order.filter(function (key) { return checked.indexOf(key) !== -1; });
      checked.forEach(function (key) {
        if (order.indexOf(key) === -1) order.push(key);
      });
      return order.slice();
    }
  };
};
