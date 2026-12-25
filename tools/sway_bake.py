# ゆれを入れる：動きを移し終えた .blend を読み、ゆれ用の骨（sway_max が書いてある骨）に「遅れてついてくる」回転をキーとして入れる。
#   blender -b MOVED.blend --python sway_bake.py -- OUT.blend [--render PREFIX] [--quality preview|final] [--rig Mini_rig]
# 計算：骨の先を、ばねでつないだ おもり として 1 コマずつ進める（位置の差で速さを持つ。sway_stiff＝元の位置へ戻る強さ、sway_damp＝速さの残り方）。
#   骨の長さは変えず、元の向きからの角度は sway_max 度まで。物理シミュレーション（布・髪）は使わない。何度やっても同じ結果になる。
import bpy, sys, os, math
from mathutils import Vector, Matrix, Quaternion
argv = sys.argv[sys.argv.index('--') + 1:]; OUT = argv[0]; opt = lambda k, d=None: argv[argv.index(k) + 1] if k in argv else d
sc = bpy.context.scene; arm = bpy.data.objects[opt('--rig', 'Mini_rig')]; AW = arm.matrix_world
bones = [pb for pb in arm.pose.bones if 'sway_max' in pb.bone.keys()]; st = {}; mxdeg = {pb.name: 0.0 for pb in bones}
for pb in bones: pb.rotation_mode = 'QUATERNION'
for f in range(sc.frame_start, sc.frame_end + 1):
    sc.frame_set(f)
    for pb in bones:      # 親が先に並ぶ（pose.bones の順）
        pb.matrix_basis = Matrix.Identity(4); bpy.context.view_layer.update(); M0 = AW @ pb.matrix; H = M0.translation.copy(); L = pb.bone.length * AW.to_scale().x; T0 = M0 @ Vector((0, pb.bone.length, 0))
        b = pb.bone; P, Pp = st.get(pb.name, (T0.copy(), T0.copy())); Pn = P + (P - Pp) * b['sway_damp'] + (T0 - P) * b['sway_stiff']; d0 = (T0 - H).normalized(); d1 = (Pn - H); d1 = d1.normalized() if d1.length > 1e-9 else d0
        q = d0.rotation_difference(d1); lim = math.radians(b['sway_max'])
        if q.angle > lim: q = Quaternion(q.axis, lim)
        Pn = H + (q @ d0) * L; st[pb.name] = (Pn, P); mxdeg[pb.name] = max(mxdeg[pb.name], math.degrees(q.angle))
        pb.matrix = AW.inverted() @ (Matrix.Translation(H) @ q.to_matrix().to_4x4() @ Matrix.Translation(-H) @ M0); bpy.context.view_layer.update(); pb.keyframe_insert('rotation_quaternion', frame=f)
bpy.ops.wm.save_as_mainfile(filepath=OUT); print('SWAY_DONE frames', sc.frame_end - sc.frame_start + 1, 'max_deg', {k: round(v, 1) for k, v in mxdeg.items()})
if opt('--render'):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import render_quality; render_quality.render(opt('--render'), opt('--quality', 'preview'))
