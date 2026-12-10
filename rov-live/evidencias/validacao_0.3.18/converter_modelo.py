import sys, torch, torch.nn as nn, torch.nn.functional as F
class SRVGGNetCompact(nn.Module):
    def __init__(self, nf=64, nconv=32, upscale=4):
        super().__init__()
        self.upscale = upscale
        self.body = nn.ModuleList([nn.Conv2d(3, nf, 3, 1, 1), nn.PReLU(nf)])
        for _ in range(nconv):
            self.body += [nn.Conv2d(nf, nf, 3, 1, 1), nn.PReLU(nf)]
        self.body.append(nn.Conv2d(nf, 3 * upscale * upscale, 3, 1, 1))
        self.upsampler = nn.PixelShuffle(upscale)
    def forward(self, x):
        out = x
        for layer in self.body: out = layer(out)
        return self.upsampler(out) + F.interpolate(x, scale_factor=self.upscale, mode='nearest')
state = torch.load(sys.argv[1], map_location='cpu', weights_only=True)
state = state.get('params_ema', state.get('params', state))
net = SRVGGNetCompact(); net.load_state_dict(state, strict=True); net.eval()
x = torch.rand(1, 3, 64, 96)
torch.onnx.export(net, x, sys.argv[2], input_names=['input'], output_names=['output'], opset_version=17,
                  dynamic_axes={'input': {2: 'h', 3: 'w'}, 'output': {2: 'H', 3: 'W'}}, dynamo=False)
import onnxruntime as ort, numpy as np
s = ort.InferenceSession(sys.argv[2], providers=['CPUExecutionProvider'])
y = s.run(None, {'input': x.numpy()})[0]
print('diff', float(np.abs(y - net(x).detach().numpy()).max()), y.shape)
import time
for w, h in [(480, 270), (640, 360), (960, 540)]:
    z = np.random.rand(1, 3, h, w).astype(np.float32); t = time.perf_counter(); s.run(None, {'input': z}); print(w, h, round(time.perf_counter() - t, 2), 's')
