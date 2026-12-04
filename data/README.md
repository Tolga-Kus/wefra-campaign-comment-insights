# Employer input data

The original WEFRA exports arrived as a ZIP on 4 December 2026. They are not committed (`data/*` is git-ignored) because they belong to the employer. Place them here as:

- data/delivery_1/{products,campaigns,posts,comments}.csv (products.csv is required for the first delivery)
- data/delivery_2/{campaigns,posts,comments}.csv (products.csv is optional from delivery 2 on, as in the original export)
- data/labelled_sample.csv (optional, Bonus A)

Alternatively, place a ZIP containing the numbered folders in this directory. The watcher reads supported packages directly and uses the same delivery receipts as it does for folders.

Do not mistake examples/ for employer data. The examples are synthetic fixtures for development and tests.
