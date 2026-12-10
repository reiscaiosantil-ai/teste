# ROV Live IA 0.3.5: captura Elgato, fluidez, partículas e nitidez

Versão experimental desenvolvida a partir da baseline 0.3.4 recuperada em
`projeto/`. Tudo funciona offline e não há dependências novas. O portátil
existente (Python 3.12 + runtime) continua valendo e só os módulos mudam.

## 1. Captura da Elgato

**Causa provável do “Não foi possível abrir a fonte”.** O código anterior fazia
uma única tentativa (`VideoCapture(índice, backend)`) e, se falhasse, mostrava
uma mensagem genérica. Não havia nome de dispositivo, nem outro backend, nem
outro formato, e nenhuma razão era informada. Sem a placa física não dá para
apontar uma causa única. As candidatas mais comuns, todas agora detectadas ou
contornadas, são:

- **Índice errado.** A webcam ou uma câmera virtual (OBS, Camera Hub) ocupa o
  índice 0, e a numeração do DirectShow e do Media Foundation pode ser diferente.
- **Placa ocupada.** 4K Capture Utility, Camera Hub, OBS, Teams ou outro programa
  com a placa aberta. A Elgato costuma aceitar um cliente por vez.
- **Privacidade do Windows.** “Permitir que aplicativos da área de trabalho
  acessem a câmera” desligado. O Windows trata a Elgato como câmera.
- **Driver.** Modelos PCIe e alguns antigos (HD60 Pro, 4K60 Pro, HD60 original)
  precisam do driver da Elgato. Sem ele, a placa não aparece como dispositivo
  de vídeo.
- **Formato.** 960 × 540 (o padrão da GUI) raramente é um modo nativo de
  captura. Saídas HDR/10 bits podem não converter para BGR.

**O que mudou.**

- `capture_devices.py` (novo) lista os dispositivos **pelo nome**, via COM com
  ctypes, na mesma ordem do índice do OpenCV, separadamente para DirectShow e
  Media Foundation. Também une as duas listas pelo caminho do dispositivo. A
  listagem roda em processo isolado: um driver travado não congela o app.
- Na GUI, o campo “Dispositivo” mostra os nomes e seleciona automaticamente a
  placa de captura Elgato. A Elgato Virtual Camera e a Facecam não são escolhidas
  no lugar da placa. O “Índice manual” continua disponível.
- Abertura com tentativas em cadeia, cada uma registrada:
  1. backend escolhido com o formato pedido;
  2. o mesmo backend em formato nativo;
  3. DirectShow com YUY2;
  4. o outro backend, usando o índice correto **daquele** backend.

  960 × 540 é pedido ao driver como 1080p e reduzido no app. O tempo para o
  primeiro quadro passou a 6 s por tentativa, e a GUI aguarda até 45 s enquanto
  há tentativas em curso.
- Uma falha agora explica cada tentativa (“DirectShow 1: não abriu; Media
  Foundation 0: abriu, sem quadros em 6 s”) e acrescenta dicas locais:
  privacidade bloqueada, programas que ocupam a placa, sinal HDMI e HDCP.
- Depois de aberta, o status mostra o dispositivo, o backend, o índice, a
  resolução e o FourCC reais. Avisos aparecem durante o vídeo em dois casos:
  **quadros pretos** (sem HDMI, HDCP ou resolução da fonte não suportada) e
  **imagem congelada**. Isso fecha o gap 12 da 0.3.4.
- O botão **Diagnóstico** e o `DIAGNOSTICO_CAPTURA.cmd` geram um relatório em
  `logs/` com:
  - sistema e backends do OpenCV;
  - dispositivos com os índices em cada backend;
  - entradas do Gerenciador de Dispositivos (câmera, mídia, VID 0FD9 da Elgato)
    com o código de erro do driver traduzido;
  - privacidade e programas em conflito;
  - teste isolado de abertura e leitura em cada backend e formato (FPS medido,
    FourCC, preto ou congelado).
- O log de cada sessão (todas as tentativas e avisos) é gravado em
  `logs/rov_live_AAAAMMDD.log`.
- `OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS=0` é definido antes do OpenCV.
  Isso evita aberturas lentas ou falhas do Media Foundation com placas de captura.

## 2. Fluidez da IA (qualidade aprovada preservada)

A baseline foi reproduzida aqui, com processo de captura real e inferência
concorrendo pela CPU: **9,0 FPS / aplicação 109 ms em 1080p**, perfil
semelhante ao do print do usuário (6,5 FPS / 116 ms). O gargalo estava fora
da rede, como já se suspeitava.

| Estágio (640 × 360, isolado) | 0.3.4 | 0.3.5 | Como |
|---|---:|---:|---|
| Limite de crominância | 16,7 ms | 2,3 ms | OpenCV/SIMD em vez de reduções int16 do NumPy; diferença ≤2 níveis em <0,1% dos pixels |
| Fusão temporal | 17,4 ms | ~12 ms | Grades de coordenadas em cache, remap com mapa único, `inRange`/`magnitude` |
| Ampliação da diferença (1080p) | 5,8 ms | ~4 ms | Caminho uint8 com deslocamento quando a diferença cabe em ±127 (caso usual); diferença ≤1 |
| Transferência e acabamento | 4 + 5 ms | 3,6 + 5 ms | Mesmas técnicas |

- **Pipeline em dois estágios paralelos.** O estágio 1 faz a fusão temporal,
  o envio à IA e o detalhe de nitidez. O estágio 2 faz a transferência da
  correção, o acabamento e a ampliação. Entre os dois há uma única vaga,
  ocupada pelo trabalho mais recente, sem fila acumulando atraso. A
  publicação nunca volta para um quadro mais antigo.
- A GUI não copia mais cada quadro para a QImage nem cria uma cópia escalada a
  cada pintura.
- **GPU.** A lista mostra os adaptadores reais (DXGI, na mesma ordem do
  `device_id` do DirectML). O padrão “Automática” escolhe o de **maior memória
  dedicada**, ou seja, a placa de 8 GB em vez da integrada. O status mostra o
  nome da GPU usada. Se o DirectML falhar ao criar a sessão, o app cai para a
  CPU e avisa, em vez de ficar sem IA.
- A métrica nova “Latência no app” vai da leitura do quadro até a publicação.
  O tempo de cada estágio aparece no rodapé.

**Medidas.** CPU Xeon de 4 núcleos a 2,1 GHz, Linux, sem GPU, vídeo 1080p
derivado da amostra 0.3.4, IA Detalhada 256 × 144, controles padrão da GUI. Os
valores são o p50 de 20 s depois de 8 s de aquecimento. Os JSON estão em
`evidencias/validacao_0.3.5/`.

| Cenário | Resolução | 0.3.4 | 0.3.5 | Latência no app (p50) |
|---|---|---:|---:|---:|
| IA em CPU | 960 × 540 | 13,4 FPS | **26,2 FPS** | 79 ms |
| IA em CPU | 1920 × 1080 | 9,0 FPS | **14,9 FPS** | 143 ms |
| IA fora da CPU (emula DirectML, 77 ms) | 960 × 540 | 15,0 FPS | **29,0 FPS** (fonte de 30) | 54 ms |
| IA fora da CPU (emula DirectML, 77 ms) | 1920 × 1080 | 9,9 FPS | **17,1 FPS** | 122 ms |

Em todos os casos, 100% dos quadros saíram com correção neural aplicada (estado
`applied`). Ganho de FPS não veio de exibir o original. A GUI completa com IA
em CPU marcou 27,6 FPS em 960 × 540. A análise Detalhada foi mantida.

## 3. Partículas e nitidez, sem inventar detalhes

**Partículas.** Encontrei três problemas na 0.3.4:

1. O teste fotométrico de alinhamento rejeitava justamente as partículas
   visíveis.
2. Partículas grandes “puxavam” o fluxo óptico. O quadro anterior alinhado
   trazia a partícula junto, e ela parecia estável.
3. O peso de supressão em 35% era só 0,28, e a correção era ampliada borrada a
   partir de 480 × 270.

Na 0.3.5:

- A validade do alinhamento vem da vizinhança, e a referência das partículas
  usa o movimento da cena numa grade grossa.
- Uma partícula confirmada (pequena, compacta, ausente nos dois quadros
  anteriores alinhados, que concordam entre si) é **limitada em resolução
  cheia ao nível observado nesses quadros reais**, com peso min(1; 2,4 ×
  restauração) e no máximo 70 níveis.
- O teto nunca cria textura. Ele só impede que o ponto fique mais claro que o
  fundo já observado.
- Marcas paradas na tela enquanto a cena se move (HUD, profundidade, logo)
  ficam num mapa de proteção persistente. Uma versão intermediária danificava
  o texto “Depth:15.00m” e foi corrigida.

Ensaio sintético com referência conhecida (1080p, panorâmica, ruído e 40
partículas por quadro):

| Medida | 0.3.4 | 0.3.5 |
|---|---:|---:|
| Excesso de brilho que sobra nas partículas (restauração 35%) | 82% | **24%** |
| Excesso de brilho que sobra nas partículas (restauração 60%) | 69% | **14%** |
| Falsos positivos sem partículas (fração de pixels) | 5,7e-5 | 1,0e-5 |
| MSE fora das partículas | 6,93 | 6,97 |

Na amostra real (`comparacao_240s_particulas.png`), muitos pontos pequenos
somem ou ficam bem mais fracos. **Partículas grandes ou lentas, que aparecem
também nos quadros anteriores, permanecem.** Não há observação real limpa
para usar, e preencher esse espaço seria inventar conteúdo.

**Nitidez.** Na 0.3.4, o padrão de 15% limitava o realce a ±1,5 nível em
640 × 360, então o efeito real era quase nulo. Na 0.3.5:

- O realce é aplicado na **resolução de saída** e só na luminância.
- Variações do tamanho do ruído estimado no próprio quadro (MAD) não são
  realçadas.
- Cada pixel fica limitado ao mínimo e ao máximo da sua vizinhança 3 × 3:
  as bordas ficam mais íngremes, mas **sem halo, anel ou valor novo**.
- Testes: em uma borda, a faixa de valores fica exatamente igual e a
  inclinação aumenta; em ruído plano, o desvio fica igual (3,01 → 3,01).
- O controle “Nitidez IA” continua em 15% por padrão. Vale experimentar 30–50%.

O visual geral continua o aprovado. A diferença média para a 0.3.4 nos quadros
de 1 s e 150 s foi de 0,1 a 0,5 nível. Veja `comparacao_1s.png` e
`comparacao_150s.png`.

## 0.3.22 — Interface redesenhada

Mudança só de apresentação: o tratamento da imagem é o mesmo da 0.3.21.

- Tema novo: cartões arredondados, campos e botões refeitos, tipografia mais leve, verde-água como cor de ação.
- Cabeçalho com marca, versão em etiqueta e uma linha de estado. "Protótipo" saiu do subtítulo.
- Barra superior agrupada: Ver (Comparar, Segure: original, Tela cheia, Modo visão) à esquerda; Registrar (Gravar, Foto PNG) à direita.
- Gravar fica vermelho com o tempo decorrido enquanto grava, e a imagem tratada mostra um selo REC.
- Exportação e reconstrução experimental foram para o cartão "03 EXPORTAÇÃO" na lateral.
- Rodapé reduzido a uma linha de telemetria e uma linha de mensagens; a nota sobre "idade no app" virou dica (passe o mouse).
- Painéis de vídeo com menos borda e título discreto.
- Limites fixos de 60 fps removidos: "FPS pedidos" aceita 120, a captura de janela aceita até 120 e a tela é atualizada a cada 8 ms. Isso NÃO faz o tratamento chegar a 120 fps (ver abaixo).
- Corrigido: duplo clique rápido sobre um controle do modo visão saía do modo.

Medição neste ambiente (Linux, 4 núcleos, sem GPU, vídeo sintético de 120 fps): 25 fps em 960×540 e 19 fps em 1920×1080, ~70–90 ms de aplicação por quadro. 120 fps exige ~8 ms por quadro.

Não validado no Windows. Capturas: `evidencias/validacao_0.3.22/`.

## 0.3.23 — Taxa alta: meta de 120 fps com a etapa por quadro na GPU

Opção nova em Ajustes finos da IA: **"Taxa alta: meta 120 fps (GPU)"**. Desligada por padrão; ligada, muda a arquitetura do tratamento ao vivo:

- O tratamento completo (WaterNet, véu, cor, contraste) roda em paralelo sobre uma cópia 640×360 do quadro mais novo, até 30 vezes por segundo, só para medir o que o tratamento faz.
- Essa medida vira um mapa afim local suave (ganho e deslocamento por cor, grade 320×180), ajustado como um filtro guiado. Em áreas lisas o ganho cai para o ganho global, nunca para zero.
- Cada quadro exibido recebe apenas `pixel × ganho + deslocamento` (mais nitidez 3×3 opcional), num grafo ONNX de 1 KB (`models/aplicar_rapido.onnx`) executado pelo ONNX Runtime em DirectML. Sem dependência nova.
- Todo pixel exibido vem do quadro atual da câmera; nada é gerado.

O que fica de fora neste modo: redução de ruído temporal, remoção de partículas, estabilização e reaplicação da correção com verificação de movimento (o mapa acompanha a cena com ~0,1 s de atraso).

Medido neste ambiente (Linux, 4 núcleos, SEM GPU; a etapa por quadro rodou na CPU), vídeo sintético de 120 fps:

| Resolução | Modo normal | Taxa alta na CPU |
|---|---|---|
| 960×540 | 25 fps | 64 fps (13 ms por quadro) |
| 1920×1080 | 19 fps | 13 fps (72 ms por quadro) |

Em 1080p sem GPU o modo é pior que o normal: não use. O resultado com GPU dedicada NÃO foi medido (não há GPU nem Windows aqui); a conta (um Resize bilinear e duas operações por pixel) cabe com folga em 8 ms numa placa dedicada, mas só a medição no PC confirma. Use `MEDIR_120FPS.cmd`.

Para 120 fps na tela também são necessários:
- fonte de 120 fps: placa de captura ou arquivo. A captura de janela usa GDI e não chega a 120 em 1080p;
- monitor de 120 Hz;
- Modo visão em monitor 1080p (pintura medida: 2,9 ms). Em Comparar são dois painéis (~4,3 ms cada) e em 1440p ampliado a pintura sozinha custa ~8,9 ms.

Também: temporizador da tela preciso (8 ms); a etapa de leitura de quadros espera 1 ms em vez de 3.

Testes: 124 passam (6 novos em `test_taxa_alta_0323.py`: grafo igual à referência ±1 nível, identidade, reprodução de um tratamento em resolução cheia, textura em áreas lisas, acompanhamento da análise, opção na interface).

## 0.3.24 — Correção do travamento do modo Taxa alta

Na 0.3.23 o modo Taxa alta encerrava o programa no Windows ("access violation") num PC com GeForce MX350: a análise da rede (WaterNet) e a etapa por quadro usavam DirectML ao mesmo tempo, em sessões diferentes. Dois relatos, um com as duas sessões executando e outro com uma sendo criada enquanto a outra executava.

- A GPU passa a servir uma tarefa só. Com a etapa por quadro na GPU, a análise da rede roda na CPU (até 5 vezes por segundo). Com a etapa por quadro na CPU, a análise continua no executor escolhido.
- Trava única para todo uso de DirectML no processo (criação e execução de sessão), para as trocas de modo.
- A sessão da etapa por quadro é criada com todas as dimensões fixas para o tamanho do quadro (mais confiável em DirectML) e refeita se o tamanho mudar.
- Medidor: `--mapa-cpu` mede a variante com a etapa por quadro na CPU e a IA na GPU. `MEDIR_120FPS.cmd` mede as duas variantes; a da CPU primeiro, para haver resultado mesmo se a da GPU falhar.

A causa foi deduzida dos dois relatos de travamento; a correção NÃO foi executada no Windows nem com GPU. Testes: 126 passam.

## 0.3.25 — Modo clássico mais fluido

Três mudanças no caminho clássico (sem IA), sem alterar os controles:

- Remoção de véu só no plano de luminância. O resultado já substituía apenas a luminância; agora a inversão é feita nesse plano (um plano em ponto flutuante em vez de três, uma conversão de cor em vez de três).
- Estimativa do véu (grade de 320 pixels, suavizada) refeita cerca de 30 vezes por segundo de vídeo e reaproveitada entre elas. A 30 fps nada muda; a 60 fps ou mais, metade ou mais dos quadros deixa de pagar a estimativa.
- No modo clássico o OpenCV usa até 4 núcleos (antes 2); com a IA ligada continua em 2.

Medido aqui (Linux, 4 núcleos), só o tratamento, por quadro:

| Resolução | Antes | Depois (vídeo de 30 fps) | Depois (vídeo de 60 fps) |
|---|---|---|---|
| 960×540 | 19,6 ms (51 fps) | 14,4 ms (70 fps) | 11,6 ms (86 fps) |
| 1920×1080 | 46,4 ms (22 fps) | 30,8 ms (32 fps) | 27,5 ms (36 fps) |

Ponta a ponta (captura de um vídeo de 120 fps + tratamento + publicação, mesmo ambiente): 960×540 de 38 para 62 fps; 1920×1080 de 14 para 21 fps.

Em 1080p o que resta é a ida e volta ao espaço Lab e o contraste local (CLAHE); mantidos para não mudar a aparência.

Diferença de imagem em relação à 0.3.24: média de 1 nível em 255, 99,9% dos pixels dentro de 10 níveis, máximo de 24 (onde um canal de cor saturava antes da soma). Não comparado em vídeo real do BlueROV.

Medidor: `benchmark_live.py --classico`. Testes: 130 passam (4 novos em `test_classico_0325.py`). Não executado no Windows.

## 0.3.26 — Clássico pela placa de vídeo; resultados medidos no PC do operador

### Medições no PC do operador (0.3.25, Windows 11, Intel 4 núcleos/8 threads, GeForce MX350 2 GB, vídeo de teste provavelmente de 50 fps)

| Modo | 960×540 | 1920×1080 |
|---|---|---|
| IA, normal | 17 fps (96 ms) | 11 fps (138 ms) |
| IA, Taxa alta, etapa por quadro na CPU | 36 fps (24,5 ms) | 9 fps (106 ms) |
| IA, Taxa alta, etapa por quadro na GPU | 50 fps (10,3 ms) | 25 fps (29 ms) |
| Clássico (0.3.25) | 49 fps (17,9 ms) | 15 fps (62 ms) |

A correção da 0.3.24 foi confirmada: nenhuma variante encerrou o programa. 60 fps neste PC só em 960×540; a MX350 não sustenta 1080p a 60.

### Mudança

- A opção passa a se chamar "Taxa alta (placa de vídeo)" e fica nos controles principais de 02 TRATAMENTO, valendo para IA e Clássico.
- No Clássico com a opção ligada, o tratamento clássico roda numa cópia 640×360 (até 30 vezes por segundo), vira o mesmo tipo de mapa afim local, e a GPU aplica o mapa em cada quadro. Só entra em ação se a etapa por quadro estiver de fato na GPU; sem GPU o clássico direto continua sendo usado (é mais rápido na CPU).
- Ajuste do mapa mais fechado para o clássico (raio 2, eps 10), porque o contraste local varia em distâncias menores.

Fidelidade medida aqui, na parte suave da mudança (a aparência): 90% reproduzida numa cena sintética de 1080p, 67% numa textura fina desfavorável. O ruído de pixel é amplificado de forma diferente (mais suave). O contraste local fica menos marcado que no clássico direto.

Estimativa para a MX350, pelos tempos já medidos da etapa por quadro: cerca de 10 ms em 960×540 e 29 ms em 1920×1080. NÃO medido com o clássico; medir com `benchmark_live.py --classico --rapido`.

Testes: 132 passam. Não executado no Windows nem com GPU.

## 4. Como atualizar no pendrive (offline)

1. Feche o ROV Live.
2. Extraia `ROV_Live_Atualizacao_0.3.5.zip` e copie **todo** o conteúdo para a
   pasta que contém `app`, `runtime` e `ROV_Live_IA.exe`. Aceite substituir.
3. Execute `ATUALIZAR_PORTATIL.cmd`. O atualizador aceita 0.3.2 a 0.3.4, faz
   backup e desfaz tudo se algo falhar.
4. Abra com `INICIAR_PORTATIL.cmd`. Para a captura, use o botão Diagnóstico
   ou `DIAGNOSTICO_CAPTURA.cmd`.

## 5. Testes executados aqui e alcance

- 78 testes passam: os 56 herdados (um ajustado para o novo limite de
  partículas) e 22 novos. Os novos cobrem:
  - equivalência numérica das otimizações;
  - nitidez sem halo;
  - partículas e proteção do HUD;
  - ordem e integridade do pipeline em dois estágios;
  - escolha de GPU e fallback;
  - cadeia de tentativas, mensagens, sinal preto ou congelado;
  - mapeamento por nome entre backends;
  - atualizador com backup e reversão.
- Ambiente: Linux, Python 3.13, OpenCV 4.11.0.86, ONNX Runtime 1.23.2 em CPU e
  Qt offscreen. **Nada aqui foi executado no Windows, com DirectML ou com
  uma Elgato física.**
- A enumeração COM (DirectShow e Media Foundation), o DXGI, o PowerShell e o
  registro de privacidade foram escritos com base nas interfaces documentadas
  do Windows e protegidos por processo isolado e `try/except`, mas não foram
  executados.
- Sem o `1029.mp4` original, as medidas usaram a amostra 0.3.4 incluída
  (metade esquerda do comparativo, 960 px, ampliada para 1080p). Essa amostra
  é mais suave e mais comprimida que a fonte real.

## 6. O que ainda precisa ser validado no Windows com a Elgato

1. **Modelo exato da Elgato** e forma de conexão (USB 3 ou PCIe). Rodar
   `DIAGNOSTICO_CAPTURA.cmd` e enviar o `.txt` de `logs/`. Isso confirma a
   listagem por nome e os índices.
2. Se a placa **não aparecer na lista**: driver da Elgato (levar o instalador
   offline no pendrive) ou código de erro do Gerenciador de Dispositivos
   mostrado no relatório.
3. Se ela **aparecer mas não abrir**: confirmar a privacidade da câmera e os
   programas em conflito, e comparar DirectShow com Media Foundation no
   relatório.
4. Se **abrir mas vier preta**: a fonte HDMI precisa estar ligada, em
   1080p/720p e sem HDCP (consoles e alguns players bloqueiam). Testar outra
   fonte HDMI.
5. Conferir o **status** depois de conectar: resolução, FourCC e FPS reais. O
   alvo é 1080p30 ou 1080p60 a partir da placa.
6. **GPU**: na lista “GPU”, verificar o nome e a memória mostrados e se o
   Gerenciador de Tarefas mostra uso do adaptador escolhido. A correspondência
   entre a ordem DXGI e o `device_id` do DirectML vem da implementação do ONNX
   Runtime e precisa ser confirmada no PC.
7. **Desempenho real**: `MEDIR_DESEMPENHO.cmd` com o `1029.mp4` e com a placa,
   em 960 × 540 e 1080p, no PC com integrada e no PC com a GPU de 8 GB. Enviar
   os JSON.
8. **Visual**: comparar 0.3.4 × 0.3.5 nos mesmos trechos de partículas e
   movimento. Verificar rastros, partículas cortadas pela metade (supressão
   parcial), HUD e o texto “Depth”, e a nitidez em 15% e 40%.
9. Abertura pelo `ROV_Live_IA.exe`, ainda sem confirmação desde a 0.3.4. O CMD
   segue como caminho confirmado.

## Riscos conhecidos

- Pequenos objetos claros reais que se movem diferente da cena (peixe pequeno,
  reflexo) podem ser atenuados como partículas. Restauração em 0% desliga isso.
- Uma partícula detectada só em parte pode ficar “cortada” por um quadro.
- Em 1080p, a CPU continua sendo o limite neste ensaio. Em PCs fracos, comece
  em 960 × 540 ou 1280 × 720.

---

# 0.3.6: visual natural, sem efeitos acumulados

Retorno do usuário sobre a 0.3.5: “ficou muito melhor”, mas com efeitos
visíveis. Na cena enviada (19:32:53) aparecem água azul-violeta saturada,
cantos escurecidos, viga amarelo-neon, brilho difuso nas bordas e discos
escuros em volta de pontos claros.

**Causas medidas.** A saturação média dobrava (47 → 89) e o brilho caía
(119 → 98). Quase tudo vinha da própria WaterNet: ela corrige o verde da água
criando violeta e escurece a cena em grande escala. A correção de 256 × 144
era ampliada sem respeitar bordas, o que gerava halos, e a resposta da rede a
um ponto isolado virava um disco ao ser ampliada.

**Mudanças:**

- Mediana 5 × 5 no mapa de correção. Remove a resposta a pontos isolados.
- Ampliação guiada pelas bordas do quadro atual (guided filter rápido). A
  correção não atravessa mais as bordas.
- Preservação do brilho em grande escala. Sai 70% do escurecimento amplo da
  rede e fica o contraste local.
- Composição natural (`TemporalRestorer.natural`):
  - a luminância vem da restauração;
  - a cor vem do quadro original, sem 60% do tom médio da água e com
    saturação no máximo ×(1 + Cor IA);
  - só 0,8 × Cor IA da cor da própria rede é misturada.
- Contraste local limitado (CLAHE clip 2 na luminância, misturado). Abre
  áreas escuras e veladas sem mudar a cor.
- A mesma composição vale no modo “só temporal”, para a aparência não
  trocar quando a IA atrasa.
- A correção antiga é reaproveitada por no máximo 1,2 s (antes até 2 s), para
  não arrastar cor atrás de bordas em movimento.
- Novos controles: **Cor IA** (padrão 30%; 100% fica perto do visual vivo da
  0.3.5) e **Contraste local IA** (padrão 50%). A exportação aceita
  `--color` e `--contrast`.

**Na cena do print:**

| Medida | Original | 0.3.5 | 0.3.6 |
|---|---:|---:|---:|
| Brilho médio | 119 | 99 | 112 |
| Saturação média / p95 | 47 / 81 | 100 / 180 | 64 / 116 |
| Contraste (desvio da luminância) | 22,6 | 49,8 | 43,5 |
| Detalhe (Laplaciano) | 6,3 | 7,2 | **8,2** |

**Fluidez (p50, mesmo ensaio).** Com a IA fora da CPU: 29,4 FPS em
960 × 540 e 18,9 FPS em 1080p. Com a IA na CPU: 24,7 e 16,2 FPS. Em todos os
casos, 100% dos quadros saíram com correção aplicada. O custo extra é de cerca
de 2 a 4 ms, dentro da variação das medidas.

**A validar no Windows.** Confirmar se Cor IA 30% e Contraste local 50% são o
melhor padrão nas cenas reais. Se quiser mais cor, suba Cor IA. Se o texto do
HUD ou o ruído ficarem realçados demais, baixe o Contraste local.

---

# 0.3.7: interface simplificada

Retorno do usuário: “a visualização ficou complicada”. O print mostrava o
painel lateral cortado à esquerda (rótulos invisíveis) e excesso de controles.

**Causa.** Listas com textos longos (nome da GPU, “IA — restauração automática”)
deixavam o conteúdo mais largo que o painel. Mesmo sem barra horizontal, o Qt
rolava o painel lateralmente para mostrar o campo em foco, e os rótulos sumiam.
Os controles do modo inativo e os da entrada não usada ficavam na tela,
desabilitados.

**Mudanças:**

- Os campos não forçam mais largura. Os rótulos vão para cima do campo quando
  falta espaço e os textos das opções foram encurtados. Testado em 1366 × 768
  com escala de 125%: rolagem lateral zero.
- **Modo simples por padrão:** Entrada, Dispositivo, Conectar, Modo, **Visual**
  e Intensidade.
- **Visual** escolhe tudo de uma vez:
  - Natural: o padrão da 0.3.6;
  - Mais detalhe: contraste local 70%, nitidez 35%, restauração 45%;
  - Cores vivas: Cor IA 90%;
  - mexer num ajuste fino muda para Personalizado.
- Seções recolhidas: “Opções de captura” (backend, resolução, FPS, formato) e
  “Ajustes finos da IA” (análise, execução, GPU, vídeo fluido e os seis ajustes).
- O painel só mostra os campos da entrada escolhida (placa, arquivo ou IP) e do
  modo escolhido (IA ou Clássico).
- Botão “Ocultar controles” (F9) deixa o vídeo com a largura toda.
- O processamento não mudou: mesmos padrões, mesma fluidez. 83 testes passam.

---

# 0.3.8: linha do tempo para vídeos

Pedido: “uma linha para controlar o trecho do vídeo (apenas se for vídeo)”.

- Abaixo dos painéis aparece **⏸ Pausar / ▶ Continuar**, uma barra de posição
  e o tempo “atual / total”. A barra **só aparece com Arquivo de vídeo
  conectado**. Não aparece para placa de captura nem câmera IP.
- Clicar na barra vai direto ao ponto; arrastar mostra o tempo e vai ao soltar.
  Com o vídeo pausado, ir a outro ponto mostra o quadro novo.
- Pausado, o processo de captura reenvia o mesmo quadro na cadência do
  arquivo. A imagem não some como “sem sinal” e dá para comparar ajustes
  (Visual, Cor, Contraste…) com a cena parada. A IA continua processando.
- Implementação: comandos de posição e de pausa em memória compartilhada com o
  processo de captura. A posição e a duração voltam nos metadados do quadro.
  Nada muda para placa ou IP.
- 85 testes passam. Os novos cobrem ir a um ponto, pausar com a imagem viva,
  ir a outro ponto pausado, continuar, e a barra visível só para arquivo.

---

# 0.3.9: melhor visualização no fundo (automático, ruído, partículas, estabilização)

Pedido: aplicar as melhorias propostas para enxergar ainda melhor.

**Visual Automático (novo padrão).** Mede, na própria cena:
- **véu:** faixa de luminância p2–p98;
- **granulação:** desvio robusto (MAD) na resolução de trabalho;
- **escuridão;**
- **partículas medidas.**

Com isso ajusta aos poucos (constante de ~1,5 s) o contraste local, a
nitidez, a redução de ruído e a restauração. Em água turva ele abre mais as
sombras e **reduz** a nitidez, porque nitidez alta contornava blocos de
compressão e partículas no teste. O rodapé mostra os valores em uso
(“Auto: contraste … nitidez …”). Natural, Mais detalhe e Cores vivas
continuam fixos.

**Redução de ruído em resolução cheia.** A cada quadro, o atual é misturado
com o anterior, alinhado por uma transformação global robusta (RANSAC sobre
o fluxo já medido), só onde os três canais concordam dentro de 10 níveis.
Não é recursivo e não deixa rastros: onde houve movimento ou partícula, o
pixel fica intacto. As faixas do HUD não são misturadas. Custa cerca de
13 ms em 1080p e é controlado por “Redução de ruído”.

**Partículas lentas.** A referência usa até 4 observações anteriores
alinhadas e descarta a mais clara. Assim, uma partícula lenta ainda visível
num quadro anterior não contamina a referência.

**Estabilização digital (opcional, desligada por padrão).**
- O movimento é medido com pontos rastreados e RANSAC, que ignora partículas
  e as faixas do HUD.
- Só o tremor é compensado: a panorâmica intencional é seguida.
- Um zoom de ~5% esconde as bordas. Em teste, o tremor caiu de 8,5 px para
  1,1 px por quadro.
- O HUD da FIFISH está gravado na imagem e acompanha a correção.
- Tentei mantê-lo parado colando o texto original, mas isso deixou letras
  duplicadas e contornos em pontos fixos. Removi para não criar artefatos.

**Medidas (mesmo ensaio, p50; IA em GPU emulada / CPU):**

| | 0.3.8 | 0.3.9 |
|---|---:|---:|
| 960 × 540 | 29,4 / 24,7 FPS | **29,7 / 27,0 FPS** |
| 1920 × 1080 | 18,9 / 16,2 FPS | **22,9 / 18,3 FPS** |

A 0.3.9 ficou mais rápida mesmo com mais processamento, porque a nitidez
passou para o estágio 2 e o alinhamento do ruído virou uma passada só.
Em todos os casos, 100% dos quadros saíram com correção aplicada.

Ensaio sintético com referência conhecida (`particulas_e_ruido.txt`):

| Medida | 0.3.8 | 0.3.9 |
|---|---:|---:|
| Partículas rápidas que sobram | 22,6% | **16,1%** |
| Partículas lentas que sobram | 49,1% | **27,3%** |
| Erro fora das partículas (MSE) | 7,3 | **5,6** (original 6,9) |

Ou seja, o ruído fica abaixo do original. 90 testes passam (3.12 e 3.13).

**A validar no Windows:**
- o Automático em cenas reais longas (se oscila, se escolhe bem);
- se a estabilização ajuda o piloto e se o HUD acompanhando incomoda;
- o FPS real no PC com GPU integrada e no de 8 GB.

---

# 0.3.10: sem falha branca e vídeo mais regular

Retorno do usuário: “ainda tá meio travadinho… ainda tem aquela falha branca,
como se o vídeo estivesse atrasando”.

**Causa da falha branca.** A correção da IA é calculada em alguns quadros e
reaplicada aos seguintes. Ela era descartada, e o quadro voltava ao véu
branco original, em três situações:
- a análise da IA atrasava mais que o prazo (0,5 s com IA rápida, reduzido
  na 0.3.6);
- a correspondência falhava em movimento rápido;
- regiões de baixa confiança ficavam sem correção, em manchas.

Num PC com a GPU disputada pela captura e pela tela, isso pisca. Uma
análise nova também trocava a correção de uma vez (brilho médio saltando até
~18 níveis).

**Correções:**
- A correção detalhada continua sendo usada onde ainda corresponde à imagem
  quando a IA atrasa. Ela passa aos poucos (1,5 s) para uma versão grossa
  (grade 8 × 5) do véu, que vale até 3 s e esmaece no fim.
- Regiões ou quadros sem correspondência recebem a versão grossa, nunca o
  véu cru.
- A correção aplicada é suavizada no tempo (~0,12 s): uma análise nova entra
  em 3–4 quadros e uma expirada sai aos poucos.
- Correções analisadas com luz ou cor muito diferentes da atual (luzes,
  cortes) recebem peso menor (mínimo 35%).
- Fluxo da reaplicação com 4 níveis de pirâmide, para deslocamentos maiores.
- O aviso “IMAGEM ATRASADA” deixou de cobrir o vídeo com texto claro. Agora é
  um selo pequeno no canto e só aparece após 1,5 s (antes 0,75 s).

**Ensaio com IA travando** (12% das análises com 0,9 s, movimento contínuo,
310 quadros):

| Medida | 0.3.9 | 0.3.10 |
|---|---:|---:|
| Quadros com véu | 83–120 | **4–12** |
| Maior salto de força | 33–43 | **8,6–11** |

Faixas de várias rodadas: o travamento simulado é aleatório.

**Causa do travamento.** Quando o PC não acompanha a fonte, o app pulava
quadros de forma irregular. Medido em 1080p aqui: 17,8 FPS com 243 pulos
irregulares em 400 quadros.

**Desempenho automático (`performance.py`).** Mede os quadros pulados. Se
passar de ~12% por mais de 1 s, sobe um nível de economia:
1. sem redução de ruído em resolução cheia;
2. também sem nitidez em resolução cheia;
3. também com resolução interna de 512 × 288.

Com quase nenhum pulo por 4 s, tenta voltar. Se a tentativa falhar logo,
espera o dobro (até 64 s), para não ficar oscilando. O rodapé mostra
“Desempenho automático: economia N”. Em 1080p aqui: **25–28 FPS com 36–79
pulos irregulares** (antes 17,8 FPS / 243).

94 testes passam (Python 3.12 e 3.13).

**A validar no Windows:** se a falha branca sumiu no PC com GPU integrada e
qual nível de economia aparece no rodapé em 960 × 540 e em 1080p.

---

# 0.3.11: mais degraus de desempenho automático

Retorno do usuário sobre a 0.3.10: o nível de economia fica **sempre em 3**.
A qualidade melhorou e o “erro branco” diminuiu muito.

**Leitura.** No nível 3, que era o máximo, o PC do usuário ainda está no
limite. Simulei isso aqui com 2 núcleos e a IA fora da CPU. Na 0.3.10,
1080p ficava no nível 3 com 23,8 FPS e 27% de quadros pulados. No nível 3,
o maior custo restante é a fusão temporal: 18 ms de 23 ms no estágio 1, com
dois fluxos ópticos, alinhamento de 4 observações e detecção de partículas
em 480 × 270.

**Novos níveis.** A análise da IA nunca é reduzida.
- **Nível 4:** fusão em 384 × 216 e guia de 160 px. Custo de 12,7 ms (era 17,8).
- **Nível 5:** fusão em 320 × 180, guia de 128 px e um único fluxo óptico.
  Custo de 6,8 ms.

Os dois mantêm 3 observações para as partículas. Com só 2, as partículas
lentas voltavam a sobrar em 48–51%.

**Ensaio sintético** (1080p, 20 quadros, mesma cena):

| Nível | Partículas rápidas restantes | Partículas lentas restantes | Erro fora delas (original 6,92) |
|---|---:|---:|---:|
| 0 a 3 | 15,6% | 24,0% | 5,61–5,80 |
| 4 | 16,9% | 27,3% | 5,60–5,74 |
| 5 | 17,7% | 27,8% | 6,60–6,65 |

**Ritmo com 2 núcleos e IA fora da CPU:**

| Resolução | 0.3.10 | 0.3.11 |
|---|---|---|
| 1080p | 23,8 FPS, 27% pulados (nível 3) | **29,2 FPS, 3% pulados** (níveis 4–5) |
| 960 × 540 | 28,3 FPS | **28,7 FPS** (níveis 1–4) |

95 testes passam.

**A validar no Windows:** qual nível aparece no rodapé no PC com GPU
integrada (esperado 4 ou 5) e se o vídeo deixou de engasgar.

---

# 0.3.12: economia extra opcional (rastro fantasma na 0.3.11)

Retorno do usuário: na 0.3.11 “voltou o rastro branco fantasma”.

**Investigação.** A única mudança entre 0.3.10 e 0.3.11 foram os níveis 4–5
(fusão temporal em 384 × 216 / 320 × 180; o nível 5 sem o teste de ida e
volta do fluxo). Ensaios realizados aqui:
- objeto claro/escuro em movimento sobre fundo fixo;
- vídeo real em panorâmica, medindo a diferença saída−entrada junto às bordas;
- perfil de correção atrás × à frente do objeto;
- governador alternando níveis.

**Nenhum reproduziu um rastro novo nos níveis 4–5:** as medidas ficaram
iguais à 0.3.10 dentro do ruído. Viu-se apenas, em todas as versões, um
halo/mancha da própria correção da IA perto de estruturas claras. A causa
no PC do usuário não está confirmada.

**Mudanças:**
- Níveis 4–5 agora são **opcionais**, em “Ajustes finos da IA” > “Economia
  extra (níveis 4 e 5)”, desligado por padrão. Desligado, o comportamento é
  igual ao da 0.3.10 (máximo nível 3). Ao desmarcar com nível acima de 3, ele
  volta na hora.
- Uma mudança só de resolução interna (troca de nível) não zera mais o
  ajuste de luminância, o que evita um salto de brilho a cada troca.
- 97 testes passam.

**Pedido ao usuário para fechar a causa:** comparar com a opção ligada e
desligada e enviar um print ou um vídeo curto (celular serve) do rastro,
dizendo o que se move (câmera, estrutura, partícula) e o nível no rodapé.

---

# 0.3.13: a IA aplicada como transformação local (mais detalhe e contraste)

Pedido: sem a placa por agora, testar o ROV Live e ver o que pode melhorar.

**Banco de testes com verdade conhecida** (`evidencias/validacao_0.3.13/cena.py`).
Cenas sintéticas com textura de metal/ferrugem, vigas, cabos finos e texto,
degradadas pelo modelo físico da água:
- I = J·t + A·(1 − t), com t = e^(−β·distância) por canal (o vermelho some
  primeiro);
- espalhamento frontal e ruído de sensor.

Medidas:
- **SSIM** de estrutura;
- **correlação e contraste do detalhe fino** em relação à verdade;
- **“detalhe falso”**: textura onde a verdade é lisa;
- **erro de cor ΔE**.

**Achados:**
1. O detalhe fino saía com só **27% do contraste real**.
2. Rodar a WaterNet em resolução maior funciona: o ONNX é totalmente
   convolucional e o resultado é idêntico em 256 × 144. Mas o ganho foi
   pequeno (contraste 0,275 → 0,297 em 640 × 360) e o custo alto (5× em CPU).
   **Não adotado por ora.**
3. A rede **estica o contraste local ~2,1×** na grade de análise (o ideal
   físico da cena era 2,6×). O invólucro desde a 0.3.6 convertia isso numa
   soma suavizada, com inclinação limitada a ±0,5, e perdia esse ganho.

**Mudança.** A correção da IA passa a ser uma **transformação local por
canal, saída ≈ a·entrada + b**:
- ajustada na grade da IA por regressão em janelas, regularizada para a = 1
  (sem mudança) onde não há variação suficiente;
- guardada como [a − 1, b];
- aplicada aos pixels reais na resolução de trabalho;
- em resolução cheia, só o **detalhe fino de luminância** recebe o ganho
  a, e apenas acima do nível de ruído estimado (nunca atenua detalhe).

É uma função linear dos pixels observados: não cria textura. Reaplicação com
movimento, versão grossa, esmaecimento e suavização continuam iguais, porque
zero = sem correção. Correções antigas aditivas ainda funcionam (a = 1).

**Resultado na cena sintética** (média de 3 cenas):

| Medida | Entrada | 0.3.12 | 0.3.13 |
|---|---:|---:|---:|
| Estrutura (SSIM) | 0,67 | 0,810 | **0,827** |
| Correlação do detalhe | 0,40 | 0,498 | **0,541** |
| Contraste do detalhe (1 = real) | 0,21 | 0,275 | **0,327** |
| Detalhe falso | 1,28 | 1,29 | 1,31 |
| Erro de cor ΔE | 39,7 | 30,0 | **29,2** |

Na amostra real, a textura da viga fica mais visível e a água menos
arroxeada, sem halos novos (`amostra_recortes_original_0312_0313.png`).

**Custo** (IA fora da CPU, nível máximo 3):

| Resolução | 0.3.12 | 0.3.13 |
|---|---:|---:|
| 960 × 540 | 28,7 FPS | 28,5 FPS |
| 1080p | 28,9 FPS | 25,9 FPS |

O detalhe em resolução cheia é desligado a partir do nível de economia 2.

**Também nesta rodada:**
- Corrigido um defeito em que a regularização do ganho atenuava regiões
  veladas.
- O teste de rastro (perfil atrás × frente de objeto em movimento) não
  piorou.
- 98 testes passam.

**Limites:**
- A cor (ΔE ~29) continua longe da verdade. O vermelho perdido na água não
  volta sem arriscar cor inventada, e o limite de cor foi mantido por
  decisão anterior (evitar violeta e neon).
- O detalhe abaixo do ruído não é recuperável.

# 0.3.14: remoção física do véu da água e visual "Máxima visibilidade"

Preparada para o teste de visibilidade no tanque. **Não validada no Windows
nem com a câmera do BlueROV**; a 0.3.13 continua disponível no visual
"Natural" (véu 0 % = mesmo caminho de antes).

**O que mudou** (`projeto/veil.py`):
- A água turva soma um véu a cada ponto: `I = J·t + A·(1 − t)`. A inversão
  `J = (I − A)/t + A` é um mapa afim ponto a ponto, guardado e aplicado como
  a correção da IA (mesma proteção de ruído). Nada é desenhado.
- `t` vem do canal escuro em azul/verde, refinado por filtro guiado e
  limitado (ganho máximo 2,5). `A` é a cor da região mais velada, suavizada
  no tempo (~1 s), sem usar as faixas de telemetria.
- Tudo é estimado no quadro atual: não há mistura temporal nova, portanto
  não há fonte nova de rastro.
- Um fator global de exposição devolve o brilho mediano e é limitado para
  não estourar áreas claras.
- A correção da IA e o véu são fundidos em um único mapa, aplicado uma vez.
- Controle novo "Remover véu da água" (ajustes finos) e visual novo
  "Máxima visibilidade" (véu 90 %, contraste 70 %, nitidez 35 %).
- O visual "Automático" passou a usar o véu (25–80 %, conforme a turbidez).

**Medidas** (bancada sintética da 0.3.13, IA Detalhada, 3 cenas):

| Medida | 0.3.13 Natural | 0.3.14 Automático | 0.3.14 Máxima visibilidade |
|---|---:|---:|---:|
| Estrutura (SSIM) | 0,833 | 0,835 | **0,843** |
| Correlação do detalhe | 0,560 | 0,565 | **0,598** |
| Contraste do detalhe (1 = real) | 0,302 | 0,424 | **0,480** |
| Detalhe falso | 1,145 | 1,200 | 1,082 |
| Erro de cor ΔE | 28,9 | 30,1 | 31,3 |

Fluidez ao vivo (1080p, servidor de 4 núcleos, IA na CPU): 23,96 FPS sem
véu e 22,88 FPS com véu 90 % (+3 a 4 ms no estágio 2). 104 testes passam.

**Limites:**
- O erro de cor piora um pouco: a água vazia escurece e fica mais azulada.
- O ganho evidencia blocos de compressão do vídeo. Na amostra (vídeo muito
  comprimido) eles ficam visíveis; aumente a taxa de bits da câmera.
- A bancada usa o mesmo modelo físico da correção, então o ganho real pode
  ser menor. Em água limpa o efeito é pequeno.
- Paredes claras e uniformes do tanque podem ser lidas como véu; o
  contraste em torno delas aumenta, sem escurecê-las.

# 0.3.15: janela de outro programa como fonte (QGroundControl)

Pedido durante o teste no tanque: o vídeo do BlueROV aparece no
QGroundControl, no mesmo computador. **Não validada no Windows**: as
chamadas ao sistema (`projeto/window_capture.py`, só `ctypes` + NumPy, sem
dependência nova) não puderam ser executadas no servidor de desenvolvimento.

- Entrada nova "Janela do computador": lista as janelas visíveis pelo título
  (QGroundControl pré-selecionado) e lembra a última escolha.
- Dois métodos, escolhidos ao conectar e mostrados no status: "janela"
  (`PrintWindow` com conteúdo completo; funciona com a janela coberta) e
  "tela" (cópia da tela na área da janela; exige janela visível). Se o
  primeiro devolver preto por 1 s e a tela tiver imagem, troca sozinho.
- A janela não pode estar minimizada. Tudo o que aparece nela é tratado.
- A resolução em "Opções de captura" vale também para janelas.
- 108 testes passam (motor com janela simulada, busca da janela, interface).

# 0.3.16: modo visão (tela cheia só com a imagem tratada)

Pedido durante o teste no tanque. **Não validada no Windows.**

- Botão "Modo visão [F10]" ou duplo clique na imagem tratada: tela cheia,
  só a imagem tratada, sem margens, título ou painéis. Esc/F10 sai e
  devolve o layout anterior (inclusive painel oculto e modo de comparação).
- Controles translúcidos desenhados sobre a imagem (linhas finas, sem
  fundo opaco): MELHORIA ON/OFF, VISUAL (alterna), ORIGINAL e SAIR, mais uma
  linha de FPS no canto. Aparecem ao mover o mouse e somem, com o cursor,
  após ~3 s.
- 109 testes passam.

# 0.3.17: imagem menos pixelada e sem estouro

Relato do teste no tanque: imagem "pixelada e estourada". Ajustada **sem
imagem do tanque** e não validada no Windows.

- `veil.soft_highlights`: o clareamento de cada ponto é contido ao se
  aproximar do limite (joelho em 50 % da folga, teto 250), monotônico; a
  gradação da entrada sobrevive em vez de virar branco. Só com véu > 0.
- Véu: ganho máximo 2,5 → 2,1, exposição máxima 1,6 → 1,4 (percentil 99
  até 215), proteção de ruído 1,5 → 2,5 σ e 60 % do ganho no detalhe fino.
- Painéis de vídeo ampliam com interpolação suave (antes, vizinho mais
  próximo: cada ponto virava um quadrado em tela grande).
- "Máxima visibilidade": véu 75 %, contraste 60 %, ruído 45 %, nitidez 20 %.
  Automático: véu 20–70 %.
- 110 testes passam. A bancada sintética não foi repetida nesta rodada.

# 0.3.18: reconstrução experimental na exportação (gera detalhe)

Pedido do usuário, como exceção consciente à regra de não inventar detalhe.
**Não validada no Windows.**

- `projeto/reconstruct.py`: Real-ESRGAN compacto (`realesr-general-x4v3`,
  BSD-3-Clause, 4,9 MB) convertido para ONNX; proveniência e hashes em
  `projeto/models/proveniencia.json`, conversor em
  `evidencias/validacao_0.3.18/converter_modelo.py`.
- Só na exportação, opcional e desligada por padrão. Roda antes do
  tratamento do ROV Live. Cada quadro leva um aviso gravado.
- Entrada da rede limitada a 640 pontos de largura; saída com o dobro (ou o
  tamanho original, se maior). Fontes acima de 640 de largura perdem o
  detalhe fino real, que é regenerado pela rede.
- Exportação por trecho (`--start`, `--seconds`), porque é lenta: 1,8 a 1,9 s
  por quadro em 4 núcleos de CPU. DirectML é tentado e volta à CPU se falhar.
- Na amostra muito comprimida, o quadriculado some, mas a imagem fica
  suave: não há detalhe fino na origem para a rede refazer
  (`original_tratado_reconstruido.png`).
- 113 testes passam.

# 0.3.19: janela capturada em pontos reais

Primeiro retorno do Windows: a captura de janela e o modo visão funcionam,
mas a imagem saiu borrada mesmo em 1920 × 1080 (captura de tela de um
navegador). Causa provável, **não confirmada**: escala de tela do Windows
(125–150 %) entregando ao processo de captura uma imagem reduzida.

- `window_capture._dpi_aware` agora define também o contexto de DPI da
  thread de captura (sempre aplicável), além do processo.
- O status mostra o tamanho capturado ("Janela aberta: L × A pontos").
- Reproduzido aqui em texto nítido 1080p: o tratamento mantém as letras,
  mas cria um brilho em volta delas (a diferença calculada em 640 × 360 é
  ampliada). Limite conhecido para texto e botões; não corrigido.
- 113 testes passam.

# 0.3.20: erro de inicialização da captura mostra a causa

Relato: "Não foi possível iniciar a captura" aparecendo repetidamente
(Windows com 86 % de memória em uso). A causa **não foi identificada**: a
mensagem era fixa e descartava a exceção.

- A caixa de erro mostra tipo e texto da exceção e grava o rastro em
  `logs/rov_live_AAAAMMDD.log`; sugere memória quando o erro é de memória.
- `Session`: se o processo de captura não inicia, a thread de análise é
  encerrada (antes ficava uma por tentativa).
- 115 testes passam.

# 0.3.21: gravação ao vivo

**Não validada no Windows.**

- `projeto/recorder.py`: grava a imagem tratada e a original do mesmo
  momento em dois MP4 (mp4v, 25 quadros/s, sem áudio) na pasta `gravacoes`.
- Mantém o tempo real com quadros irregulares (repete ou pula quadros no
  arquivo) e codifica em thread própria com fila curta: se faltar CPU,
  perde quadros no arquivo em vez de atrasar o vídeo ao vivo.
- Botão "Gravar [R]", tecla R e item REC na barra do modo visão; encerra e
  salva ao desconectar ou fechar.
- O tamanho por minuto citado no leia-me é uma estimativa, não foi medido.
- 118 testes passam.
