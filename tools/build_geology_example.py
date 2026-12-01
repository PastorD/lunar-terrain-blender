"""Build and render an Apollo 17 example of the 1.7 age/rock model, CPU Cycles."""
from pathlib import Path
import sys,os,json
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import bpy
from mathutils import Vector
import lunar_terrain as addon
from lunar_terrain import builder


def run():
    out=ROOT/'build/geology-release';out.mkdir(parents=True,exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True);addon.register()
    s=bpy.context.scene;p=s.lunar_terrain;p.site='APOLLO17';bpy.ops.lunar.apply_preset()
    p.download_first=False;p.outer_radius=20000;p.detail_radius=25;p.mesh_spacing=.14
    p.seed=170017;p.samples=48;p.micro_density=12;p.micro_craters=.3
    assert bpy.ops.lunar.build()=={'FINISHED'}
    s.render.engine='CYCLES';s.cycles.device='CPU';s.render.threads_mode='FIXED';s.render.threads=8
    s.render.resolution_x=1200;s.render.resolution_y=900;s.render.resolution_percentage=100
    s.render.image_settings.file_format='PNG'
    base=s.camera
    obj=next(o for o in s.objects if o.type=='MESH' and 'diameter' in o.data.attributes)
    n=len(obj.data.vertices);xyz=np.empty((n,3),np.float32);d=np.empty(n,np.float32)
    obj.data.vertices.foreach_get('co',xyz.ravel());obj.data.attributes['diameter'].data.foreach_get('value',d)
    candidates=np.where((d>=1.)&(np.linalg.norm(xyz[:,:2],axis=1)<20))[0]
    if not len(candidates):candidates=np.where(d>=1.)[0]
    i=candidates[np.argmax(d[candidates])];target=Vector(xyz[i])+Vector((0,0,float(d[i])*.15))
    camera=bpy.data.objects.new('Lunar • boulder detail',bpy.data.cameras.new('Boulder detail lens'))
    s.collection.objects.link(camera);camera['example_only']=True
    # Oblique illumination shows physical joints without the opposition peak
    # overwhelming their contrast. The Sun and material remain unchanged.
    camera.location=target+builder.direction(225,23)*float(d[i])*3.5
    camera.rotation_euler=(target-camera.location).to_track_quat('-Z','Y').to_euler()
    camera.data.lens=50;camera.data.clip_end=150000
    s.camera=base
    s.render.filepath=str(out/'Apollo17_AgeAware.png');bpy.ops.render.render(write_still=True)
    s.camera=camera;s.render.filepath=str(out/'Boulder_Detail.png');bpy.ops.render.render(write_still=True)
    s.camera=base;s.render.filepath='//Apollo17_AgeAware.png'
    note=bpy.data.texts.new('START_HERE.md')
    note.write('Apollo 17 — age-aware terrain, Lunar Terrain 1.7.0\n\n'
        'F12 renders the active surface camera. Select Lunar • boulder detail '
        'for the close view. All terrain, rock geometry and shaders are embedded.\n'
        'Install Lunar Terrain 1.7.0 to regenerate: N → Lunar → Geology, crater ages and rocks.\n'
        'Regional age is a prior, not an age assigned to every crater. '
        'Apollo rock k is photographic; metre-scale diffusion extrapolates a 50–500 m study.\n'
        'Inspect Lunar_crater_catalog.json in the Text Editor for ages and provenance.\n'
        'Model: https://github.com/PastorD/lunar-terrain-blender/blob/main/docs/Geology_Model.md\n')
    bpy.ops.wm.save_as_mainfile(filepath=str(out/'Apollo17_AgeAware.blend'))
    report=json.loads(p.stats);report.update(blender=bpy.app.version_string,
        boulder_detail_diameter_m=float(d[i]),render_samples=s.cycles.samples,
        validation='CPU Cycles example; synthetic crater ages and rock population, not a reconstruction')
    (out/'Apollo17_AgeAware.json').write_text(json.dumps(report,indent=2)+'\n')
    print('GEOLOGY EXAMPLE',json.dumps(dict(rocks=n,hero_diameter=float(d[i]),output=str(out))),flush=True)


if __name__=='__main__':
    code=0
    try:run()
    except Exception:
        import traceback;traceback.print_exc();code=1
    sys.stdout.flush();sys.stderr.flush();os._exit(code)
