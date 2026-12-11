# SSB Dash Framework testdata

In this module you can find testdata and generators to create it.

Note that generated testdata should be kept in folders such as:

src/ssb_dash_framework_testdata/{domain}/data/**

These folders are ignored by git to avoid cluttering the repo with unneccesary contents and changes.

Ideally demos should use data generated on-demand.

## Altinn

To create data use 'uv run src/ssb_dash_framework_testdata/altinn/seed_altinn.py --extra-units N' where N can be replaced to create a larger amount of demo data.
