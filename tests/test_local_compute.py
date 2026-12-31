import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image
from fastapi import HTTPException
from app import compute
from app.portrait import refine
from app.finishing import adjust
from app.selection import harmonize


class LocalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = patch.object(compute.config, "data_dir", Path(tmp.name))
        config.start()
        self.addCleanup(config.stop)
        with Image.open("web/samples/camera.png") as source:
            self.image = source.convert("RGB")

    def test_skin_is_local_and_skips_non_faces(self):
        out, level = refine(self.image, .6)
        self.assertIsNotNone(level)
        self.assertNotEqual(out.tobytes(), self.image.tobytes())
        self.assertEqual(out.crop((0,0,150,150)).tobytes(),self.image.crop((0,0,150,150)).tobytes())
        blank = Image.new("RGB",(128,128),"gray")
        self.assertEqual(refine(blank,1), (blank,None))

    def test_device_failure(self):
        with patch.object(compute, "execute", side_effect=RuntimeError()):
            with self.assertRaises(HTTPException):
                compute.choose(compute.Choice(device="missing"))
            self.assertEqual(compute.preference(),"cpu")
            expected = adjust(self.image,detail=1.25)
            (compute.config.data_dir/"compute.txt").write_text("missing")
            self.assertEqual(adjust(self.image,detail=1.25).tobytes(), expected.tobytes())
            self.assertIn("CPU",compute.last)

    def test_gpu_parity(self):
        devices=compute.status()["devices"]
        if not devices:
            self.skipTest("OpenCL GPU unavailable")
        def process():
            return np.asarray(adjust(refine(self.image,.65)[0],1.07,1.03,1.05,1.35),dtype=int)
        cpu=process()
        compute.choose(compute.Choice(device=devices[0]))
        gpu=process()
        self.assertEqual(compute.last,devices[0])
        self.assertLess(np.abs(cpu-gpu).mean(),.1)

    def test_match_reduces_small_exposure_gap(self):
        image = Image.new("RGB",(64,64),(100,100,100))
        result = harmonize(image,[100,0,0],[115,0,0])
        self.assertTrue(100 < result.getpixel((0,0))[0] < 115)
