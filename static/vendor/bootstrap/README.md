Bootstrap 5.3.9, stored locally (no CDN). The `sourceMappingURL` comments were removed from the
two files because the .map files aren't included, and the production static-file step
(collectstatic with WhiteNoise's manifest storage) refuses references to missing files.
