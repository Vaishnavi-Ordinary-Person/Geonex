
// ============================================================
// GEONEX V9 - LAND TRANSFORMATION DETECTION
// Study Area: Vijayawada, Andhra Pradesh
// Comparison: 2020 vs 2025
// ============================================================


// 1. STUDY AREA

var roi = ee.Geometry.Rectangle([
  80.2, 16.0,
  80.8, 16.6
]);

Map.centerObject(roi, 10);

Map.addLayer(roi, {color: 'yellow'}, 'Study Area');


// 2. CLASS NAMES AND COLORS

var classNames = ee.List([
  'Forest',
  'Agriculture',
  'Built-up',
  'Water',
  'Grassland',
  'Barren'
]);

var classPalette = [
  '006400',
  'FFFF00',
  'FF0000',
  '0000FF',
  '7CFC00',
  'D2B48C'
];


// 3. CLOUD MASKING

function maskClouds(image) {

  var scl = image.select('SCL');

  var mask = scl.neq(1)
    .and(scl.neq(3))
    .and(scl.neq(8))
    .and(scl.neq(9))
    .and(scl.neq(10))
    .and(scl.neq(11));

  return image
    .updateMask(mask)
    .select([
      'B2', 'B3', 'B4',
      'B8', 'B11', 'B12'
    ])
    .multiply(0.0001)
    .copyProperties(image, ['system:time_start']);
}


// 4. SPECTRAL INDICES

function addIndices(image) {

  var ndvi = image.normalizedDifference(
    ['B8', 'B4']
  ).rename('NDVI');

  var ndwi = image.normalizedDifference(
    ['B3', 'B8']
  ).rename('NDWI');

  var mndwi = image.normalizedDifference(
    ['B3', 'B11']
  ).rename('MNDWI');

  var ndbi = image.normalizedDifference(
    ['B11', 'B8']
  ).rename('NDBI');

  var evi = image.expression(
    '2.5 * ((NIR - RED) / (NIR + 6 * RED - 7.5 * BLUE + 1))',
    {
      NIR: image.select('B8'),
      RED: image.select('B4'),
      BLUE: image.select('B2')
    }
  ).rename('EVI');

  var savi = image.expression(
    '1.5 * ((NIR - RED) / (NIR + RED + 0.5))',
    {
      NIR: image.select('B8'),
      RED: image.select('B4')
    }
  ).rename('SAVI');

  var bsi = image.expression(
    '((SWIR + RED) - (NIR + BLUE)) / ((SWIR + RED) + (NIR + BLUE))',
    {
      SWIR: image.select('B11'),
      RED: image.select('B4'),
      NIR: image.select('B8'),
      BLUE: image.select('B2')
    }
  ).rename('BSI');

  return image.addBands([
    ndvi, ndwi, mndwi,
    ndbi, evi, savi, bsi
  ]);
}


// 5. SEASONAL COMPOSITES
// FIX: Use advance(1, 'month') for Q4 end date.
// This correctly creates January 1 of the next year.

function getSeason(year, startMonth, endMonth) {

  var start = ee.Date.fromYMD(
    year,
    startMonth,
    1
  );

  var end = ee.Date.fromYMD(
    year,
    endMonth,
    1
  );

  var collection = ee.ImageCollection(
    'COPERNICUS/S2_SR_HARMONIZED'
  )
    .filterBounds(roi)
    .filterDate(start, end)
    .filter(ee.Filter.lt(
      'CLOUDY_PIXEL_PERCENTAGE',
      60
    ))
    .map(maskClouds);

  print(
    year + ' Month ' + startMonth + ' images',
    collection.size()
  );

  var composite = collection
    .median()
    .clip(roi);

  return addIndices(composite);
}


// 6. YEARLY FEATURES

function getYearFeatures(year) {

  print('Creating ' + year + ' features');

  var q1 = getSeason(year, 1, 4);
  var q2 = getSeason(year, 4, 7);
  var q3 = getSeason(year, 7, 10);

  // Correct Q4: October 1 to January 1 next year.
  var q4Start = ee.Date.fromYMD(year, 10, 1);
  var q4End = q4Start.advance(3, 'month');

  var q4Collection = ee.ImageCollection(
    'COPERNICUS/S2_SR_HARMONIZED'
  )
    .filterBounds(roi)
    .filterDate(q4Start, q4End)
    .filter(ee.Filter.lt(
      'CLOUDY_PIXEL_PERCENTAGE',
      60
    ))
    .map(maskClouds);

  print(year + ' Q4 images', q4Collection.size());

  var q4 = addIndices(
    q4Collection.median().clip(roi)
  );

  function renameSeason(image, suffix) {

    return image.rename(
      image.bandNames().map(function(name) {
        return ee.String(name).cat(suffix);
      })
    );
  }

  var features = renameSeason(q1, '_Q1')
    .addBands(renameSeason(q2, '_Q2'))
    .addBands(renameSeason(q3, '_Q3'))
    .addBands(renameSeason(q4, '_Q4'));

  return features.clip(roi);
}


// 7. CREATE YEARLY DATA

var features2020 = getYearFeatures(2020);

var features2021 = getYearFeatures(2021);

var features2025 = getYearFeatures(2025);

print(
  'TOTAL FEATURES',
  features2021.bandNames().size()
);


// 8. ESA WORLD COVER

var worldCover = ee.ImageCollection(
  'ESA/WorldCover/v200'
).first().select('Map');

var reference = worldCover.remap(
  [10, 40, 50, 80, 30, 60],
  [1, 2, 3, 4, 5, 6]
).rename('class').clip(roi);

Map.addLayer(
  reference,
  {
    min: 1,
    max: 6,
    palette: classPalette
  },
  'Reference Land Cover 2021',
  false
);


// 9. TRAINING SAMPLES

var trainingImage = features2021.addBands(reference);

var trainingSamples = trainingImage.stratifiedSample({

  numPoints: 600,

  classBand: 'class',

  region: roi,

  scale: 20,

  seed: 42,

  geometries: true,

  tileScale: 4

});

print('TRAINING SAMPLES', trainingSamples.size());

print(
  'SAMPLES PER CLASS',
  trainingSamples.aggregate_histogram('class')
);


// 10. TRAINING AND VALIDATION SPLIT

var randomSamples = trainingSamples.randomColumn(
  'random',
  42
);

var trainingSet = randomSamples.filter(
  ee.Filter.lt('random', 0.7)
);

var validationSet = randomSamples.filter(
  ee.Filter.gte('random', 0.7)
);

print('TRAINING SET', trainingSet.size());

print('VALIDATION SET', validationSet.size());


// 11. RANDOM FOREST CLASSIFIER

var classifier = ee.Classifier.smileRandomForest({

  numberOfTrees: 500,

  minLeafPopulation: 2,

  bagFraction: 0.7,

  seed: 42

}).train({

  features: trainingSet,

  classProperty: 'class',

  inputProperties: features2021.bandNames()

});


// 12. ACCURACY ASSESSMENT

var validated = validationSet.classify(classifier);

var confusionMatrix = validated.errorMatrix(
  'class',
  'classification',
  [1, 2, 3, 4, 5, 6]
);

print('CONFUSION MATRIX', confusionMatrix);

print('OVERALL ACCURACY', confusionMatrix.accuracy());

print('KAPPA', confusionMatrix.kappa());

print(
  'PRODUCER ACCURACY',
  confusionMatrix.producersAccuracy()
);

print(
  'CONSUMER ACCURACY',
  confusionMatrix.consumersAccuracy()
);


// 13. FEATURE IMPORTANCE

print(
  'FEATURE IMPORTANCE',
  classifier.explain().get('importance')
);


// 14. CLASSIFY 2020 AND 2025

var classified2020 = features2020
  .classify(classifier)
  .rename('landcover')
  .clip(roi);

var classified2025 = features2025
  .classify(classifier)
  .rename('landcover')
  .clip(roi);


// 15. BEFORE AND AFTER MAPS

Map.addLayer(
  classified2020,
  {
    min: 1,
    max: 6,
    palette: classPalette
  },
  'Land Cover 2020'
);

Map.addLayer(
  classified2025,
  {
    min: 1,
    max: 6,
    palette: classPalette
  },
  'Land Cover 2025'
);


// 16. LAND TRANSFORMATION DETECTION

var commonMask = classified2020.mask()
  .and(classified2025.mask());

var before = classified2020.updateMask(commonMask);

var after = classified2025.updateMask(commonMask);

var changed = before.neq(after).rename('changed');

Map.addLayer(
  changed.selfMask(),
  {palette: ['FF00FF']},
  'All Land Transformations'
);


// 17. TRANSITION CODES

var transition = before.multiply(10)
  .add(after)
  .rename('transition')
  .updateMask(changed);

print('TRANSITION IMAGE', transition);


// 18. DISPLAY TRANSFORMATION TYPES

Map.addLayer(
  transition.eq(13).selfMask(),
  {palette: ['FF0000']},
  'Forest to Built-up',
  false
);

Map.addLayer(
  transition.eq(23).selfMask(),
  {palette: ['FFA500']},
  'Agriculture to Built-up',
  false
);

Map.addLayer(
  transition.eq(31).selfMask(),
  {palette: ['00FF00']},
  'Built-up to Forest',
  false
);

Map.addLayer(
  transition.eq(42).selfMask(),
  {palette: ['00FFFF']},
  'Water to Agriculture',
  false
);

Map.addLayer(
  transition.eq(56).selfMask(),
  {palette: ['A0522D']},
  'Grassland to Barren',
  false
);


// 19. TRANSITION AREA CALCULATION

var areaImage = ee.Image.pixelArea()
  .divide(10000)
  .rename('area_ha')
  .addBands(transition);

var transitionAreas = areaImage.reduceRegion({

  reducer: ee.Reducer.sum().group({

    groupField: 1,

    groupName: 'transition'

  }),

  geometry: roi,

  scale: 20,

  maxPixels: 1e13,

  tileScale: 8

});

print(
  'AREA OF EACH LAND TRANSFORMATION (HECTARES)',
  transitionAreas
);


// 20. INDIVIDUAL TRANSITION REPORT

var groups = ee.List(
  transitionAreas.get('groups')
);

var detailedReport = ee.FeatureCollection(

  groups.map(function(item) {

    var group = ee.Dictionary(item);

    var code = ee.Number(
      group.get('transition')
    ).toInt();

    var fromClass = code.divide(10)
      .floor()
      .toInt();

    var toClass = code.mod(10)
      .toInt();

    return ee.Feature(null, {

      'Transition_Code': code,

      'From': classNames.get(
        fromClass.subtract(1)
      ),

      'To': classNames.get(
        toClass.subtract(1)
      ),

      'Area_Hectares': group.get('sum')

    });

  })

);

print('INDIVIDUAL LAND TRANSITIONS', detailedReport);

print(
  'TRANSITIONS SORTED BY AREA',
  detailedReport.sort('Area_Hectares', false)
);


// 21. TOTAL CHANGED AREA

var changedArea = ee.Image.pixelArea()
  .divide(10000)
  .updateMask(changed)
  .rename('area');

var totalChangedArea = changedArea.reduceRegion({

  reducer: ee.Reducer.sum(),

  geometry: roi,

  scale: 20,

  maxPixels: 1e13,

  tileScale: 8

});

print('TOTAL CHANGED AREA (HECTARES)', totalChangedArea);


// 22. TOTAL COMPARABLE AREA

var comparableAreaImage = ee.Image.pixelArea()
  .divide(10000)
  .updateMask(commonMask)
  .rename('area');

var totalComparableArea = comparableAreaImage.reduceRegion({

  reducer: ee.Reducer.sum(),

  geometry: roi,

  scale: 20,

  maxPixels: 1e13,

  tileScale: 8

});

print(
  'TOTAL COMPARABLE AREA (HECTARES)',
  totalComparableArea
);


// 23. PERCENTAGE CHANGED

var changedValue = ee.Number(
  totalChangedArea.get('area')
);

var comparableValue = ee.Number(
  totalComparableArea.get('area')
);

var changedPercentage = changedValue
  .divide(comparableValue)
  .multiply(100);

print(
  'PERCENTAGE OF LAND TRANSFORMED',
  changedPercentage
);


// 24. EXPORT TRANSITION MAP

Export.image.toDrive({

  image: transition.toInt16(),

  description: 'GeoNex_Land_Transformation_2020_2025',

  folder: 'GeoNex',

  fileNamePrefix: 'GeoNex_Transition_Map_2020_2025',

  region: roi,

  scale: 20,

  maxPixels: 1e13

});


// 25. EXPORT TRANSITION REPORT

Export.table.toDrive({

  collection: detailedReport,

  description: 'GeoNex_Transition_Area_Report',

  folder: 'GeoNex',

  fileNamePrefix: 'GeoNex_Transition_Areas_2020_2025',

  fileFormat: 'CSV'

});


// 26. EXPORT CLASSIFIED MAPS

Export.image.toDrive({

  image: classified2020.toInt8(),

  description: 'GeoNex_Land_Cover_2020',

  folder: 'GeoNex',

  fileNamePrefix: 'GeoNex_Land_Cover_2020',

  region: roi,

  scale: 20,

  maxPixels: 1e13

});

Export.image.toDrive({

  image: classified2025.toInt8(),

  description: 'GeoNex_Land_Cover_2025',

  folder: 'GeoNex',

  fileNamePrefix: 'GeoNex_Land_Cover_2025',

  region: roi,

  scale: 20,

  maxPixels: 1e13

});


print('====================================');

print('GEONEX V9 ANALYSIS COMPLETED');

print('====================================');

// GEONEX: LIGHTWEIGHT MAP DISPLAY

Map.addLayer(
  classified2020.reproject({
    crs: 'EPSG:3857',
    scale: 60
  }),
  {
    min: 1,
    max: 6,
    palette: classPalette
  },
  'Land Cover 2020 - Lightweight'
);

Map.addLayer(
  classified2025.reproject({
    crs: 'EPSG:3857',
    scale: 60
  }),
  {
    min: 1,
    max: 6,
    palette: classPalette
  },
  'Land Cover 2025 - Lightweight'
);

Map.addLayer(
  changed.reproject({
    crs: 'EPSG:3857',
    scale: 60
  }).selfMask(),
  {
    palette: ['FF00FF']
  },
  'Land Transformation - Lightweight'
);
