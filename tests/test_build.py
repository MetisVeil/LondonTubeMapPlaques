"""The build as a whole: what it does when a lookup is down."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests

from tubemap import build as pipeline


class Build(unittest.TestCase):
    def test_an_outage_at_wikipedia_does_not_stop_the_map(self):
        down, up = mock.MagicMock(), mock.MagicMock()
        down.build.side_effect = requests.ConnectionError("no route to host")
        printed = io.StringIO()

        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(printed), \
                mock.patch.multiple(pipeline, SOURCES=[], LOOKUPS={"people": down, "stations": up},
                                    plaque_stations=mock.DEFAULT, exports=mock.DEFAULT,
                                    mapdata=mock.DEFAULT) as made:
            pipeline.build(Path(folder) / "london.db")

        assert "keeping the last build's - ConnectionError" in printed.getvalue()
        up.build.assert_called_once()
        made["exports"].export_categories.assert_called_once()
        made["mapdata"].export.assert_called_once()
