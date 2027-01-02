"""Production promotion, SDK bounds and output ceiling regression."""
import contextlib
import copy
import io
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
from openrgb.utils import ZoneType
from src import engine
from examples.keystone.staging import prepare_rapid_assimilation as helper
from examples.keystone.staging import stage_expanded_collective_spectrum as expanded
from examples.keystone.staging.promote_collective_dread import promote
import test_melt_isolation

class ReleaseTests(unittest.TestCase):
    def test_production_promotion_and_bounds(self):
        fixture=test_melt_isolation.MeltIsolationTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        root=fixture.root
        with contextlib.redirect_stdout(io.StringIO()):
            for variant,bars in (("continuous",False),("flash",False),("flash",True),
                                 ("routed",False),("routed",True),("routed-core",False),
                                 ("collective-spectrum",False)):
                helper.prepare(root,variant,bars)
        before={p:p.read_bytes() for kind in ("profiles","sequences") for p in (root/kind).glob("*.json")}
        with contextlib.redirect_stdout(io.StringIO()):
            promote(root,engine,helper,expanded)
        for p,data in before.items():
            self.assertEqual(p.read_bytes(),data)
        self.assertEqual(engine.CONFIG["max_output_component"],38)
        self.assertEqual(engine.CONFIG["resize_on_start"],{"aura00.argb":30,"motherboard.argb.01":30})
        self.assertEqual(engine.load_sequence("collective-dread")["duration"],9.5)
        self.assertEqual(set(engine.load_profile("collective-dread").values()),{(3,4,0)})
        for rgb in ((255,255,255),(210,230,92),(3,4,0),(0,0,0)):
            self.assertEqual(engine.output_color(rgb),expanded.test_color(rgb))
        managed=engine.resize_targets(engine.CONFIG,engine.CONTROLLERS,engine.ADDRESSES)
        devices=[]
        for i,(alias,definition) in enumerate(engine.CONTROLLERS.items()):
            sel=definition["selector"]
            zones=[]
            for j,n in enumerate(definition["zone_lengths"]):
                count=managed.get((alias,j),(n,n))[0]
                z=NS(leds=[None]*count,type=ZoneType.LINEAR,name=definition.get("zone_names",[str(k) for k in range(len(definition["zone_lengths"]))])[j],set_color=Mock())
                z.resize=Mock(side_effect=lambda size,z=z: setattr(z,"leds",[None]*size))
                zones.append(z)
            devices.append(NS(name=sel["name"],device_id=i,metadata=NS(serial=sel.get("serial"),location="address "+sel.get("address","")),zones=zones,leds=[None]*sum(len(z.leds) for z in zones),data=NS(zones=[NS(leds_min=0,leds_max=60) for z in zones]),modes=[NS(name="Direct")],active_mode=0,update=Mock()))
        client=NS(devices=devices)
        first=next(d for d in devices if d.name==engine.CONTROLLERS[next(iter(managed))[0]]["selector"]["name"])
        idx=next(iter(managed))[1]
        first.data.zones[idx].leds_max=59
        with self.assertRaisesRegex(RuntimeError,"bounds"):
            engine.reconcile_managed_sizes(client)
        self.assertFalse(any(z.resize.called for d in devices for z in d.zones))
        first.data.zones[idx].leds_max=60
        with patch.object(engine,"sleep"),contextlib.redirect_stdout(io.StringIO()):
            engine.reconcile_managed_sizes(client)
            for d in devices:
                d.leds=[None]*sum(len(z.leds) for z in d.zones)
            engine.reconcile_managed_sizes(client,restore=True)
        self.assertEqual(len(first.zones[idx].leds),30)
        cfg=copy.deepcopy(engine.CONFIG)
        cfg["max_output_component"]=255
        with self.assertRaises(ValueError):
            engine.validate_engine_config(cfg)

if __name__=="__main__":
    unittest.main()
