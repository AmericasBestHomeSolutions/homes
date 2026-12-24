/* Featured row on the homepage. Homes show in this order while Available, through the end of `until` (New York time). */
window.FEATURED_HOMES = {
 "until": "2027-01-07",
 "duplex": [
  "newportnews-va-918-28th",
  "newportnews-va-727-30th",
  "newportnews-va-1124-28th",
  "newportnews-va-651-42nd"
 ],
 "ids": [
  "newportnews-va-918-28th",
  "newportnews-va-727-30th",
  "newportnews-va-1124-28th",
  "newportnews-va-651-42nd",
  "newportnews-va-815-30th",
  "newportnews-va-1248-26th",
  "newportnews-va-1224-26th",
  "newportnews-va-1030-36th",
  "newportnews-va-1031-37th",
  "newportnews-va-1118-42nd",
  "newportnews-va-639-42nd"
 ]
};

/* The featured homes still open today, in list order. Nothing after `until`, and never a Pending or Sold home. */
window.featuredNow = function(listings){
  var f = window.FEATURED_HOMES || {};
  var today = new Date().toLocaleDateString("en-CA", {timeZone: "America/New_York"});
  if (!f.ids || today > f.until) return [];
  return f.ids.map(function(id){ return (listings || []).filter(function(h){ return h.id === id; })[0]; })
    .filter(function(h){ return h && /^(|available)$/i.test(String(h.status || "").trim()); });
};
