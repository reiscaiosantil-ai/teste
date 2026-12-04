"""Offline export: every decoded frame, constant source FPS, without audio."""
import argparse,os,sys,time
from pathlib import Path
import cv2,numpy as np
from processing import Enhancer,Settings

def export(source,dest,quality='fast',backend='auto',device_id=0,strength=.8,noise=0.0,sharp=0.0,specks=0.0,restore=0.0,color=0.3,contrast=0.5,auto=False,stabilize=0.0,dehaze=0.0,reconstruct=False,recon_width=640,start_s=0.0,seconds=0.0):
    src,dst=Path(source).resolve(),Path(dest).resolve()
    if src==dst:raise ValueError('Escolha outro nome para a saída.')
    tmp=Path(str(dst)+'.rov-part.mp4')
    if tmp.exists():raise ValueError('Arquivo temporário já existe; escolha outro destino.')
    cap=cv2.VideoCapture(str(src));writer=None;n=0;start=time.perf_counter()
    try:
        if not cap.isOpened():raise ValueError('Não foi possível abrir o vídeo.')
        fps=cap.get(cv2.CAP_PROP_FPS)
        if not np.isfinite(fps) or not 1<=fps<=240:raise ValueError('FPS inválido para exportar. Use outro vídeo de taxa constante.')
        total=int(cap.get(cv2.CAP_PROP_FRAME_COUNT));enhancer=Enhancer()
        # 0.3.18: optional excerpt (start/length) and EXPERIMENTAL reconstruction.
        first=int(round(max(0.,start_s)*fps))
        if first>0:
            if total>0 and first>=total:raise ValueError('O início escolhido está depois do fim do vídeo.')
            cap.set(cv2.CAP_PROP_POS_FRAMES,first)
        if total>0:total-=first
        if seconds>0:
            wanted=max(1,int(round(seconds*fps)));total=min(total,wanted) if total>0 else wanted
        recon=None
        if reconstruct:
            from reconstruct import Reconstructor,stamp
            recon=Reconstructor(backend,device_id,recon_width)
        settings=Settings(mode='ai',quality=quality,backend=backend,device_id=device_id,strength=strength,ai_noise=noise,ai_sharp=sharp,ai_specks=specks,ai_restore=restore,ai_color=color,ai_contrast=contrast,ai_auto=auto,stabilize=stabilize,ai_dehaze=dehaze)
        while True:
            if seconds>0 and n>=total:break
            ok,frame=cap.read()
            if not ok:break
            if recon is not None:frame=recon.process(frame)
            if writer is None:
                h,w=frame.shape[:2]
                if w%2 or h%2:raise ValueError('Exportação MP4 exige dimensões pares.')
                writer=cv2.VideoWriter(str(tmp),cv2.VideoWriter_fourcc(*'mp4v'),fps,(w,h))
                if not writer.isOpened():raise RuntimeError('Encoder MP4 indisponível.')
            result=enhancer.process(frame,settings,1/fps)
            if recon is not None:result=stamp(result.copy())
            writer.write(result);n+=1
            if recon is not None:
                left=(total-n)*(time.perf_counter()-start)/n if total>0 else 0
                print(f'Reconstruindo {n}/{total if total>0 else "?"} quadros • {recon.milliseconds/1000:.1f} s por quadro ({"/".join(recon.providers[:1])}) • faltam ~{left/60:.0f} min {recon.note}',flush=True)
            elif n==1 or n%10==0:print(f'Exportando {n}/{total if total>0 else "?"} quadros • {enhancer.status}',flush=True)
        if n==0:raise ValueError('Nenhum quadro decodificado.')
        if total>0 and n<total:raise ValueError(f'Leitura incompleta: {n}/{total}; saída não confirmada.')
        writer.release();writer=None
        os.replace(tmp,dst)
        print(f'Concluído: {n} quadros; {time.perf_counter()-start:.1f} s de processamento. Sem áudio.',flush=True)
        return n
    finally:
        cap.release()
        if writer is not None:writer.release()
        if tmp.exists():tmp.unlink()

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('source');p.add_argument('dest');p.add_argument('--quality',default='fast',choices=['fast','detail']);p.add_argument('--backend',default='auto',choices=['auto','cpu']);p.add_argument('--device',type=int,default=0);p.add_argument('--strength',type=float,default=.8);p.add_argument("--noise",type=float,default=0);p.add_argument("--sharp",type=float,default=0);p.add_argument("--specks",type=float,default=0);p.add_argument("--restore",type=float,default=0);p.add_argument("--color",type=float,default=.3);p.add_argument("--contrast",type=float,default=.5);p.add_argument("--auto",action="store_true");p.add_argument("--stabilize",type=float,default=0);p.add_argument("--dehaze",type=float,default=0);p.add_argument("--reconstruct",action="store_true");p.add_argument("--recon-width",type=int,default=640);p.add_argument("--start",type=float,default=0);p.add_argument("--seconds",type=float,default=0);a=p.parse_args()
    cv2.setNumThreads(2)
    try:export(a.source,a.dest,a.quality,a.backend,a.device,a.strength,a.noise,a.sharp,a.specks,a.restore,a.color,a.contrast,a.auto,a.stabilize,a.dehaze,a.reconstruct,a.recon_width,a.start,a.seconds)
    except Exception as e:print('Falha: '+str(e),flush=True);sys.exit(1)
