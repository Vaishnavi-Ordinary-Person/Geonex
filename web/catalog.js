async function getScenes(lat, lon, month) {
  const [year, m] = month.split("-").map(Number);

  const last = new Date(
    Date.UTC(year, m, 0)
  ).getUTCDate();

  const query = new URLSearchParams({
    collections: "sentinel-2-l2a",

    intersects: JSON.stringify({
      type: "Point",
      coordinates: [lon, lat]
    }),

    datetime:
      month + "-01T00:00:00Z/" +
      month + "-" + last + "T23:59:59Z",

    limit: 50
  });

  const url =
    "https://earth-search.aws.element84.com/v1/search?";

  const response = await fetch(url + query, {
    signal: AbortSignal.timeout(30000)
  });

  if (!response.ok) {
    throw Error("Earth Search HTTP " + response.status);
  }

  return (await response.json()).features;
}