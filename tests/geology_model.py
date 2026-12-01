"""Numerical invariants and real Blender builds for the age-aware generator.

Run with the official bpy 5.2.1 wheel: python tests/geology_model.py
"""
from pathlib import Path
from types import SimpleNamespace
import json, os, sys, math
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import bpy
import lunar_terrain as addon
from lunar_terrain import geology,crater_age,rocks,dem,surface,builder
from lunar_terrain.rock_field import CraterRockField


def run():
    result=dict(blender=bpy.app.version_string,checks=[])
    def ok(name,**values):
        result['checks'].append(dict(check=name,passed=True,**values))
        print('PASS',name,values,flush=True)
    assert bpy.app.version[:3]==(5,2,1)
    bpy.ops.wm.read_factory_settings(use_empty=True);addon.register()
    p=bpy.context.scene.lunar_terrain;p.download_first=False
    p.outer_radius=100;p.detail_radius=10;p.mesh_spacing=.30;p.micro_density=0;p.micro_craters=0
    cfg=addon.snapshot(p)
    ref=geology.reference_geology()
    assert abs(float(geology.diffusivity(50,ref))-.462)<.005
    assert abs(float(geology.diffusivity(500,ref))-3.88)<.02
    q,t,h,visible=crater_age.profile_table()
    volume=np.sum(h*q,axis=1)
    assert np.ptp(volume)<1e-11, np.ptp(volume)
    depth=h.max(axis=1)-h[:,0]
    assert np.all(np.diff(depth)<0) and h[0].max()>h[-1].max()
    assert abs(np.ptp(crater_age.profile(q,visible))-.025)<.0001
    ok('Published diffusivity units and conservative radial diffusion',visible_tau=visible)
    d=np.geomspace(.52,10,100)
    assert np.allclose(crater_age.population_weights(d,ref),1)
    young=dict(ref,age=.2);old=dict(ref,age=2800)
    assert np.all(crater_age.population_weights(d,young)<crater_age.population_weights(d,old))
    for g in (young,old,dict(ref,age=0)):
        ages,tau=crater_age.sample_ages(np.random.default_rng(17),d,g)
        assert (ages<=g['age']).all() and (tau<=visible).all() and (ages>=0).all()
    assert crater_age.population_weights(d,dict(ref,age=0)).sum()==0
    ok('Young-surface depletion, old-surface saturation, age bounds and CE6 normalization')
    rows=np.array([[0,0,4,1,0,0,0,0,1,.1],[0,0,1,1,0,0,0,0,10,.2],
                   [10,0,1,1,0,0,0,0,10,.2],[0,0,6,1,0,0,0,0,20,.2]])
    kept,removed=crater_age.remove_obliterated(rows)
    assert removed==1 and len(kept)==3
    ok('Younger larger crater erases only covered older smaller centre')
    g=geology.resolve(SimpleNamespace(**dict(vars(cfg),latitude=-41.6385,longitude=-153.9852)))
    assert g['key']=='CE6' and g['k']==.00179
    cfg_unknown=SimpleNamespace(**dict(vars(cfg),latitude=0.,longitude=160.))
    assert geology.resolve(cfg_unknown)['key']=='UNKNOWN'
    cfg_polar=SimpleNamespace(**dict(vars(cfg),latitude=-85.,longitude=160.))
    assert geology.resolve(cfg_polar)['terrain']=='HIGHLAND'
    ok('Actual coordinate lookup, wrapped longitude and explicit unknown/polar priors')
    dummy=SimpleNamespace(crater_rows=[[0,0,8,1,0,0,0,0,.01,0.]])
    field=CraterRockField(dummy,20.,1.)
    pts=field.sample(np.random.default_rng(9),60000)
    r=np.hypot(pts[:,0],pts[:,1]);rim=((r>4)&(r<7)).sum()/(math.pi*(49-16))
    background=((r>12)&(r<18)).sum()/(math.pi*(324-144))
    assert rim>1.8*background and len(pts)==60000
    worn=CraterRockField(SimpleNamespace(crater_rows=[[0,0,8,1,0,0,0,0,100.,visible]]),20.,1.)
    assert float(worn.weight(np.array([5.]),np.array([0.]))[0])<float(field.weight(np.array([5.]),np.array([0.]))[0])
    ok('Rim enhancement decays with age without changing sampled count',rim_background_ratio=float(rim/background))
    sites=[]
    for site in ('APOLLO17','CE6','BLUEGHOST','CH3','SOUTH','MOONBASE','VIPER','NOBILE2','MALAPERT'):
        p.site=site;bpy.ops.lunar.apply_preset();p.micro_density=0;p.micro_craters=0
        cfg=addon.snapshot(p);terrain=surface.Surface(dem.TerrainDEM(cfg.latitude,cfg.longitude),cfg)
        for _ in terrain.prepare():pass
        assert np.isfinite(terrain.height(np.linspace(-50,50,151),np.zeros(151))).all()
        assert all(row[8]<=terrain.geology['age'] for row in terrain.crater_rows)
        sites.append(dict(site=site,age_myr=terrain.geology['age'],craters=terrain.crater_count,
                          k=terrain.geology['k'],basis=terrain.geology['rock_basis']))
    ok('All nine presets use age-bounded finite terrain',sites=sites)
    p.site='APOLLO17';bpy.ops.lunar.apply_preset();p.micro_density=0;p.micro_craters=0
    cfg=addon.snapshot(p);terrain=surface.Surface(dem.TerrainDEM(cfg.latitude,cfg.longitude),cfg)
    for _ in terrain.prepare():pass
    coupled=surface.rock_samples(terrain,cfg)
    cfg.crater_rock_coupling=0
    uniform=surface.rock_samples(terrain,cfg)
    assert np.array_equal(coupled[1],uniform[1])
    assert not np.array_equal(coupled[0],uniform[0])
    for zone in coupled[-1]:
        assert abs(zone['realized_area_fraction']-zone['expected_area_fraction'])<.005
    assert set(coupled[3]//12)=={0,1,2}
    assert geology.select_rock_lod(np.array([3.,.05]),np.array([400.,1.])).tolist()==[2,1]
    ok('Coupling preserves exact diameters/counts and large distant rocks retain detail',rocks=len(coupled[0]))
    counts=[]
    for index in (12,0,24):
        mesh=bpy.data.meshes.new('test-rock');rocks.populate_mesh(mesh,123,index)
        v=np.empty((len(mesh.vertices),3),np.float32);mesh.vertices.foreach_get('co',v.ravel())
        assert abs(rocks.hull_area(v[:,:2])-math.pi/4)<1e-5
        assert np.isfinite(v).all();counts.append(len(v));bpy.data.meshes.remove(mesh)
    assert counts[0]<counts[1]<counts[2]
    ok('Three rock mesh tiers preserve projected area',vertices_low_medium_high=counts)
    user=bpy.data.objects.new('Keep user object',None);bpy.context.scene.collection.objects.link(user)
    assert bpy.ops.lunar.build()=={'FINISHED'}
    stats=json.loads(p.stats);assert stats['rock_lod_counts']['large_boulder']>0
    text=bpy.data.texts[stats['crater_catalog_text']]
    assert len(json.loads(text.as_string())['craters'])==stats['craters']
    prototypes=[o for o in bpy.data.objects if 'lunar_prototype_index' in o]
    assert len(prototypes)==36
    # Simulate a saved 1.6 rock bank, then upgrade geometry and instance indices.
    for o in prototypes:
        if o['lunar_prototype_index']>=24:bpy.data.objects.remove(o,do_unlink=True)
        else:o.data['lunar_rock_schema']=2
    assert bpy.ops.lunar.update_rocks()=={'FINISHED'}
    assert len([o for o in bpy.data.objects if 'lunar_prototype_index' in o])==36
    before=set(bpy.data.objects);owner=p.last_owner
    cfg=addon.snapshot(p);cfg.max_rocks=1
    job=builder.Build(bpy.context.scene,cfg,addon.cache_path())
    try:
        for _ in job.steps():pass
        raise AssertionError('Budget failure expected')
    except ValueError:pass
    assert set(bpy.data.objects)==before and p.last_owner==owner
    assert bpy.ops.lunar.clear()=={'FINISHED'}
    assert user.name in bpy.context.scene.objects
    assert not any(t.get(builder.OWNER) for t in bpy.data.texts)
    ok('Real build, saved crater catalogue, legacy rock upgrade, rollback and cleanup')
    addon.unregister();result['passed']=True
    (ROOT/'tests/geology_results.json').write_text(json.dumps(result,indent=2)+'\n')


if __name__=='__main__':
    code=0
    try:run()
    except Exception:
        import traceback;traceback.print_exc();code=1
    sys.stdout.flush();sys.stderr.flush();os._exit(code)
