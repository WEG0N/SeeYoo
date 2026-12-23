# SeeYoo

Suas câmeras no computador, **direto pela rede de casa**: **Yoosee / GW (Gwell)**, **iCSee / XMEye** e câmeras com **RTSP**, para **Windows 10 e 11**.

Vídeo ao vivo com som, gravação, linha do tempo, avisos que reconhecem pessoa, animal e veículo, câmera que gira e página para ver e controlar pelo celular dentro de casa. **Sem conta, sem nuvem, sem anúncios, sem telemetria.**

[![Licença: GPL-3.0](https://img.shields.io/badge/licen%C3%A7a-GPL--3.0-5DCAA5.svg)](LICENSE.txt)
[![Versão](https://img.shields.io/github/v/release/WEG0N/SeeYoo?label=vers%C3%A3o&color=5DCAA5)](../../releases/latest)
[![Downloads](https://img.shields.io/github/downloads/WEG0N/SeeYoo/total?label=downloads&color=5DCAA5)](../../releases)
[![Site](https://img.shields.io/badge/site-weg0n.github.io%2FSeeYoo-04342C)](https://weg0n.github.io/SeeYoo/)

🌐 **Página do projeto:** https://weg0n.github.io/SeeYoo/
⬇️ **Baixar:** [SeeYoo-Instalador.exe](../../releases/latest/download/SeeYoo-Instalador.exe) (148 MB)

> O SeeYoo é uma **versão modificada do [YooFree](https://github.com/Wennington123/YooFree)**, de Wennington123, sob a mesma licença. Não é uma versão oficial do YooFree e não tem ligação com a Yoosee, a Gwell, o iCSee ou o XMEye.

<p align="center">
  <img src="docs/img/icone.svg" width="112" alt="Ícone do SeeYoo">
</p>

## Sumário

- [Demonstração](#demonstração)
- [O que ele faz](#o-que-ele-faz)
- [Câmeras que funcionam](#câmeras-que-funcionam)
- [Pré-requisitos](#pré-requisitos)
- [Instalação](#instalação)
  - [Atualizar](#atualizar)
  - [Desinstalar](#desinstalar)
- [Uso](#uso)
  - [Adicionar a câmera](#adicionar-a-câmera)
  - [Atalhos do teclado](#atalhos-do-teclado)
  - [Gravações](#gravações)
  - [Avisos](#avisos)
  - [Posições e seguir](#posições-e-seguir)
  - [Ver no celular, dentro de casa](#ver-no-celular-dentro-de-casa)
  - [Privacidade e trava](#privacidade-e-trava)
- [Perguntas frequentes](#perguntas-frequentes)
- [O que ele não faz](#o-que-ele-não-faz)
- [Diagnóstico](#diagnóstico)
- [Contribuição](#contribuição)
  - [Rodar do código](#rodar-do-código)
  - [Testes](#testes)
  - [Gerar o instalador](#gerar-o-instalador)
  - [Publicar uma versão](#publicar-uma-versão)
  - [Estrutura do repositório](#estrutura-do-repositório)
- [O que mudou em relação ao YooFree](#o-que-mudou-em-relação-ao-yoofree)
- [Segurança](#segurança)
- [Licença e créditos](#licença-e-créditos)
- [Contato](#contato)

## Demonstração

As telas são do aplicativo de verdade. As cenas são desenhos animados feitos para a demonstração: nenhuma casa real aparece aqui.

| Todas as câmeras | Uma câmera, com os controles |
|---|---|
| ![Quatro câmeras ao vivo na mesma tela](docs/img/grade.webp) | ![Câmera da entrada ao vivo, com os botões e as setas de mover](docs/img/vivo.webp) |
| **Linha do tempo** | **Todas as gravações juntas, na mesma hora** |
| ![Gravação do dia com marcas coloridas dos eventos](docs/img/gravacoes.webp) | ![Quatro gravações tocando no mesmo instante](docs/img/juntas.webp) |
| **Lista de eventos, com foto** | **Avisar quando alguém cruza a linha** |
| ![Eventos com foto, hora e câmera](docs/img/eventos.webp) | ![Linha desenhada no chão da entrada](docs/img/linha.webp) |
| **Resumo do dia** | **Tema claro** |
| ![Resumo do dia por câmera, com gráfico por hora](docs/img/resumo.webp) | ![Grade de câmeras no tema claro](docs/img/claro.webp) |

## O que ele faz

**Ver**

- 📹 Vídeo ao vivo H.265 ou H.264, decodificado pela placa de vídeo quando ela dá conta (ou pelo processador)
- 🔊 Som da câmera
- 🔲 Todas as câmeras na mesma tela
- 🔍 Zoom de 1x a 5x na roda do mouse, e o zoom da própria câmera, se ela tiver
- ✨ Realce: sombras mais abertas e contornos mais nítidos, feito na placa de vídeo
- 💡 Clarear a imagem escura, girar e tirar foto
- 🪟 Janelinha que fica por cima dos outros programas
- 🖥️ Tela de vigia: câmeras em tela cheia, sem o monitor apagar
- 🔁 Reconexão sozinha quando a câmera cai

**Gravar**

- ⏺️ Pelo botão, o tempo todo ou só quando algo se mexe (guardando 5 segundos antes)
- 🎞️ Sem recomprimir: a qualidade é a da câmera e o processador descansa
- 🕒 Linha do tempo do dia, com marcas coloridas para pessoa, animal, veículo, som e movimento
- 🧩 Gravações de todas as câmeras tocando juntas, na mesma hora
- ✂️ Marcar início e fim e salvar só o trecho
- 🛡️ Proteger um trecho, para nunca ser apagado
- 💾 Limite de espaço de 10 a 500 GB; ao encher, saem as mais antigas

**Avisar**

- 🚶 Pessoa, 🐕 animal ou 🚗 veículo, reconhecidos **no seu computador**
- 📏 Alguém cruzou uma linha que você desenhou
- ⏱️ Pessoa parada por muito tempo
- 🐾 Área do pet: o pote, a caminha, o portão
- 🔔 Som alto (latido, batida, grito, vidro)
- 🙈 Câmera tapada ou virada, e câmera sem imagem
- 🎨 Áreas ignoradas, pintadas com o mouse: TV, cortina, árvore
- 📅 Horário e dias da semana por câmera, e o resumo do dia

**Mover**

- 🕹️ Setas na tela e no teclado; segurar move sem parar, e a imagem desliza entre um passo e outro
- 👆 Arrastar a imagem para apontar a câmera (Yoosee)
- 📌 Posições guardadas: um clique leva a câmera de volta
- 🎯 Girar sozinha para seguir pessoa ou animal

**Cuidar**

- 🔒 Trava com senha ou Windows Hello
- 🌙 Modo privacidade: para de receber imagem e som, por um tempo ou até você desligar
- 📱 Página para o celular, dentro de casa: ver, mover a câmera, gravar e abrir eventos e gravações
- 🔄 Atualização pelo próprio aplicativo
- 📦 Backup das configurações (sem as senhas)
- 🎨 Tema claro e escuro

## Câmeras que funcionam

| | Yoosee / GW | iCSee / XMEye | Outras com RTSP |
|---|---|---|---|
| **Vídeo ao vivo e gravação** | ✅ | ✅ | ✅ |
| **Som** | ✅ | ✅ | ✅ se a câmera mandar em G.711 |
| **Mover pelas setas** | ✅ | ✅ | Depende da câmera (ONVIF) |
| **Avisos e reconhecimento** | ✅ | ✅ | ✅ |
| **Posições guardadas e seguir** | ✅ | ❌ | ❌ |
| **Achar sozinho na rede** | ✅ | ✅ | ✅ se usar porta comum |
| **Já testado com** | câmera real | câmera simulada | câmera simulada |

> Tem uma iCSee/XMEye ou outra câmera RTSP? Conte se funcionou em uma [issue](../../issues). Isso ajuda muito.

Câmeras a bateria costumam dormir e não respondem pela rede local.

## Pré-requisitos

| | Requisito |
|---|---|
| **Windows** | Windows 10 22H2 ou Windows 11, **64 bits (Intel/AMD)**. Testado no Windows 11 |
| **Espaço** | 330 MB para o aplicativo, mais o que você escolher para as gravações |
| **Rede** | Computador e câmera na **mesma rede de casa** (cabo ou Wi-Fi) |
| **Câmera** | Já configurada no aplicativo oficial dela e ligada ao Wi-Fi |

O instalador já traz tudo: Python, Qt, FFmpeg e o reconhecimento. Não precisa instalar mais nada nem ser administrador.

## Instalação

1. Baixe o [**SeeYoo-Instalador.exe**](../../releases/latest/download/SeeYoo-Instalador.exe).
2. Abra o arquivo. Se aparecer **"O Windows protegeu o computador"**, clique em **Mais informações** e depois em **Executar assim mesmo**.
3. Clique em **Instalar**. Ele cria o atalho no Menu Iniciar e, se você quiser, na área de trabalho.

<p align="center"><img src="docs/img/instalador.webp" width="430" alt="Instalador do SeeYoo"></p>

> **Por que o Windows avisa?** O instalador não tem assinatura digital paga, então o Windows não conhece o autor. Para conferir se o arquivo é o mesmo publicado aqui, compare o SHA-256 com o da [página da versão](../../releases/latest):
>
> ```powershell
> Get-FileHash .\SeeYoo-Instalador.exe
> ```

**Sem janela**, para quem instala por script:

```powershell
.\SeeYoo-Instalador.exe /S                       # instala na pasta padrão
.\SeeYoo-Instalador.exe /S /pasta=D:\SeeYoo      # em outra pasta
.\SeeYoo-Instalador.exe /S /sematalho            # sem atalho na área de trabalho
```

A pasta padrão é `%LOCALAPPDATA%\Programs\SeeYoo`.

### Atualizar

O SeeYoo pergunta ao GitHub, uma vez por dia, se há versão nova. Quando houver, abra **Ajustes → Atualização** e clique em **Atualizar**. Ele baixa o instalador, confere o tamanho e o SHA-256, troca os arquivos e abre de novo. Nada é instalado sem o seu clique.

Dá para desligar a procura diária no mesmo lugar. Também dá para baixar o instalador novo e abrir por cima: câmeras, configurações e gravações continuam.

### Desinstalar

**Configurações do Windows → Aplicativos → SeeYoo → Desinstalar.** Suas câmeras e configurações ficam guardadas, a não ser que você marque a opção de apagar. **Vídeos e fotos nunca são apagados.**

## Uso

### Adicionar a câmera

1. Configure a câmera no aplicativo oficial dela, como de costume.
2. No SeeYoo, clique em **+** e depois em **Procurar na rede**. Escolha a câmera na lista.
3. Se ela pedir senha, abra **Senha e tipo de câmera**.

<p align="center"><img src="docs/img/busca.webp" width="640" alt="Lista de câmeras achadas na rede"></p>

Se não achar, digite o IP da câmera. Ele aparece no roteador ou no aplicativo oficial, nas informações de rede da câmera. Fixe esse IP no roteador (reserva DHCP) para ele não mudar.

**Outra (RTSP):** informe o IP, o usuário, a senha e o caminho RTSP que o fabricante indica.

**Já usava o YooFree no computador?** O SeeYoo importa as câmeras na primeira vez que abre.

### Atalhos do teclado

| Tecla | Na câmera ao vivo |
|---|---|
| Setas | Mover a câmera |
| `1` a `8` | Ir para uma posição guardada |
| `O` | Posições |
| `+` / `-` | Zoom |
| `M` | Som |
| `F` | Tela cheia |
| `P` | Tirar foto |
| `G` | Gravar e parar |
| `H` | Gravações |
| `E` | Eventos |
| `A` | Avisos |
| `L` | Clarear |
| `N` | Realce |
| `R` | Girar a imagem |
| `J` | Janelinha |
| `V` | Tela de vigia |
| `Ctrl`+`L` | Trancar (com a trava ligada) |
| `Backspace` | Voltar |

| Tecla | Nas gravações |
|---|---|
| `Espaço` | Tocar e pausar |
| `←` / `→` | Voltar 10 s e avançar 30 s |
| `B` / `N` | Evento anterior e próximo |
| `I` / `O` | Marcar início e fim do trecho |

### Gravações

- Pelo botão e trechos salvos: `Vídeos\SeeYoo`
- Gravação automática: `Vídeos\SeeYoo\Gravação contínua`, em partes de até 10 minutos
- Fotos: `Imagens\SeeYoo`

São arquivos MP4 comuns, que abrem em qualquer programa. A gravação automática começa **desligada**: ligue em **Gravações → Gravar**. O limite padrão é de 30 GB, e só a gravação automática é apagada quando ele enche; o que você salvou pelo botão e o que protegeu ficam.

### Avisos

Abra uma câmera e aperte `A`. O reconhecimento usa o modelo [D-FINE](https://github.com/Peterande/D-FINE), roda no processador do seu PC e só olha quando algo se mexe. Ele sabe dizer que é uma pessoa, mas **não sabe quem é**.

<p align="center"><img src="docs/img/avisos.webp" width="640" alt="Avisos: reconhecer pessoa, animal e veículo"></p>

O SeeYoo precisa estar aberto para gravar e avisar. Ao fechar a janela com algo ligado, ele continua perto do relógio; para sair de verdade, clique com o botão direito no ícone. Em **Ajustes** dá para abrir com o Windows.

### Posições e seguir

Com o zoom em 1x, arraste a imagem ao vivo: a câmera gira até onde você soltou. Pela rede local, uma Yoosee aceita um passo a cada 0,7 segundo; o SeeYoo suaviza o que aparece na tela, mas não gira mais rápido que isso.

Só em câmeras Yoosee, que não informam para onde estão apontadas. O SeeYoo guarda uma imagem de cada posição e acha o caminho de volta comparando com a imagem ao vivo.

Seguir gira a câmera devagar: acompanha quem fica no lugar, não quem só passa. Sem ver ninguém por 30 segundos, ela volta.

### Ver no celular, dentro de casa

<img src="docs/img/celular.webp" width="210" align="right" alt="Página do SeeYoo na largura de um celular">

1. Abra **Ajustes → Trava e navegador** e ligue **Ver as câmeras em outros aparelhos da casa**.
2. Crie uma senha com 8 caracteres ou mais.
3. No celular, no mesmo Wi-Fi, digite o endereço que aparece, como `http://192.168.0.10:8090`.
4. Se não abrir, o Windows está bloqueando a entrada. Quando ele perguntar sobre o Python, permita em redes privadas, e confira se o seu Wi-Fi está marcado como rede privada.

O computador precisa estar ligado com o SeeYoo aberto. Pela página dá para ver e ouvir, mover a câmera, usar as posições, dar zoom com os dedos, tirar foto, gravar, clarear, girar, ligar o modo privacidade e abrir eventos e gravações. Cadastrar câmera, mudar avisos e senhas, só no computador.

Para deixar a página só para ver, desligue **Deixar mover a câmera e abrir gravações pela página**, no mesmo lugar.

A senha não viaja pela rede, mas a página usa `http`, sem criptografia: quem tem acesso à sua rede pode, em tese, ver o que passa. **Não abra essa porta no roteador.**

<br clear="right">

### Privacidade e trava

- **Modo privacidade** (olho riscado): o SeeYoo para de receber imagem e som e não grava. A câmera segue ligada, então outros aplicativos ainda podem vê-la.
- **Trava** (`Ctrl`+`L`): pede a senha ou o Windows Hello para mostrar as câmeras. Os vídeos na pasta Vídeos não ficam trancados.

## Perguntas frequentes

**Preciso da senha da câmera?**
Depende dela. Muitas Yoosee entram sem senha. Quando a câmera pede, o SeeYoo avisa. A senha fica no Gerenciador de Credenciais do Windows, nunca em um arquivo.

**Ele manda algo para a internet?**
Só pergunta ao GitHub qual é a versão mais nova, uma vez por dia, e dá para desligar. Nenhuma imagem, som, senha ou lista de câmeras sai da sua rede.

**Funciona fora de casa?**
Não direto. O caminho seguro é uma VPN até a rede de casa, como WireGuard ou Tailscale.

**Posso continuar usando o aplicativo oficial?**
Sim, os dois funcionam juntos. Algumas câmeras aceitam poucas conexões ao mesmo tempo; se a imagem não vier, feche o aplicativo oficial.

**A imagem fica preta.**
Feche outros programas que estejam vendo a câmera e tire e ponha a câmera na tomada. Se continuar, abra uma [issue](../../issues) com o modelo da câmera e o [diagnóstico](#diagnóstico).

**Ouço a câmera, mas dá para falar por ela?**
Ainda não. A fala usa um caminho próprio de cada fabricante.

**Quantas câmeras ele aguenta?**
Não há limite fixo; depende do seu PC e do Wi-Fi. As gravações de todas juntas mostram até 9 ao mesmo tempo.

**Lê o cartão de memória da câmera ou a nuvem do fabricante?**
Não. O SeeYoo grava no seu computador.

**O antivírus reclamou.**
O instalador é novo e não tem assinatura paga, então alguns antivírus desconfiam. Confira o SHA-256. Se preferir, [rode do código](#rodar-do-código).

## O que ele não faz

- Não tem versão para celular, Mac ou Linux. Para isso, use o [YooFree](https://github.com/Wennington123/YooFree).
- Não funciona fora de casa sem VPN.
- Não fala pela câmera.
- Não reconhece rostos nem diferencia um pet de outro.
- Não substitui um sistema de alarme: PC desligado, falta de luz ou de rede param tudo.

## Diagnóstico

O registro de erros fica em `%LOCALAPPDATA%\SeeYoo\seeyoo.log`. Ele não guarda imagens nem senhas, mas pode ter o nome da sua pasta de usuário e o IP da câmera na rede: **leia antes de colar em uma issue**.

Para gravar medições (quadros por segundo, atraso, quedas) a cada 10 segundos:

```powershell
& "$env:LOCALAPPDATA\Programs\SeeYoo\python\python.exe" "$env:LOCALAPPDATA\Programs\SeeYoo\app\main.py" --relatorio medicoes.txt
```

Se o vídeo falhar na sua placa de vídeo, acrescente `--cpu`.

## Contribuição

Ideias, relatos e correções são bem-vindos nas [issues](../../issues). Não aceitamos nada que ponha nuvem, telemetria, anúncios ou rastreamento.

### Rodar do código

Precisa do Windows de 64 bits e do [Python 3.12](https://www.python.org/downloads/).

```powershell
git clone https://github.com/WEG0N/SeeYoo.git
cd SeeYoo
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python app\main.py
```

O reconhecimento usa um modelo de 41 MB que não cabe no repositório. Baixe [`dfine-small.onnx`](../../releases/download/v1.0.0/dfine-small.onnx) e ponha em `app\seeyoo\assets\modelos\`. Sem ele, o resto funciona.

### Testes

São 279 testes. Nenhum precisa de câmera nem de internet: eles sobem câmeras simuladas em `127.0.0.1`.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
Get-ChildItem app\tests\test_*.py | ForEach-Object { .venv\Scripts\python $_.FullName }
```

### Gerar o instalador

O instalador leva um Python próprio, na pasta `python`:

1. Baixe o [Python 3.12.10 embeddable, 64 bits](https://www.python.org/downloads/release/python-31210/) e extraia em `python\`.
2. Deixe o `python\python312._pth` assim:
   ```
   python312.zip
   .
   Lib\site-packages
   ..\app
   import site
   ```
3. Instale as bibliotecas e monte:
   ```powershell
   py -3.12 -m pip install --target python\Lib\site-packages -r requirements.txt
   python\python.exe instalador\montar.py
   ```

O resultado sai em `instalador\saida\SeeYoo-Instalador.exe`. O [`montar.py`](instalador/montar.py) copia só o que o aplicativo usa, seguindo as DLLs que cada peça pede, e compila o instalador com o C# que já vem no Windows.

### Publicar uma versão

1. Mude `__version__` em `app/seeyoo/__init__.py`.
2. Rode os testes e gere o instalador.
3. Crie a versão com a tag `v` + número (como `v1.1.0`) e anexe o arquivo com o nome exato **`SeeYoo-Instalador.exe`**.

O aplicativo só oferece versões com esse arquivo e com o SHA-256 informado pelo GitHub. Em um fork, mude também `REPO`, no mesmo arquivo.

### Estrutura do repositório

```
app/
  main.py             entrada do aplicativo
  seeyoo/core/        conversa com as câmeras: RTSP, DVRIP (XMEye), ONVIF, senhas
  seeyoo/media/       vídeo, som, gravação, movimento, reconhecimento, posições
  seeyoo/ui/          telas (Qt Quick)
  seeyoo/assets/web/  página do navegador
  seeyoo/*.py         câmeras, histórico, avisos, trava, página, atualização
  tests/              testes com câmeras simuladas
instalador/           instalador, desinstalador e o script que monta tudo
docs/                 página do projeto (GitHub Pages)
```

O ramo `seeyoo` é o do projeto. O `main` é a cópia do YooFree, sem mudanças.

## O que mudou em relação ao YooFree

O SeeYoo partiu da versão 0.3.2 do YooFree para computador. De lá vieram a conversa com as câmeras (RTSP, H.264/H.265, DVRIP e ONVIF) e as descobertas sobre o protocolo delas, que são a base de tudo.

São novos: a interface em Qt Quick, o vídeo pela placa de vídeo, o som, a gravação contínua com linha do tempo, os avisos e o reconhecimento, as posições, a página do navegador, a trava, a atualização e o instalador. A lista completa está em [NOTICE.md](NOTICE.md).

Uma das correções, para câmeras que juntam SPS, PPS e IDR no mesmo pacote e ficavam com a tela preta, foi relatada ao projeto original na [issue 63](https://github.com/Wennington123/YooFree/issues/63).

## Segurança

- Fala só com as câmeras que você cadastrou, dentro da sua rede. A única consulta externa é a de versão nova, ao GitHub.
- As senhas ficam no Gerenciador de Credenciais do Windows e não vão no backup.
- A página do navegador vem desligada, exige senha, recusa endereços de fora da rede de casa e faz esperar depois de senhas erradas. Ela só aceita uma lista fechada de comandos, e dá para deixá-la só para ver.
- Instala só para o seu usuário e nunca pede administrador.
- A atualização confere tamanho e SHA-256. Isso protege contra arquivo estragado ou trocado no caminho, não contra a conta do GitHub ser invadida.

Achou uma falha de segurança? Abra uma issue dizendo só que achou, sem os detalhes, para combinarmos um jeito reservado de receber.

## Licença e créditos

[GPL-3.0-or-later](LICENSE.txt). Pode usar, estudar, mudar e distribuir, mantendo a mesma licença e o código aberto. Sem garantia.

- **[YooFree](https://github.com/Wennington123/YooFree)**, de Wennington123 e colaboradores: o projeto original
- [python-dvr](https://github.com/OpenIPC/python-dvr) (MIT): protocolo das câmeras XMEye
- [D-FINE](https://github.com/Peterande/D-FINE) (Apache 2.0): modelo de reconhecimento
- [Qt / PySide6](https://www.qt.io/), [FFmpeg](https://ffmpeg.org/) via [PyAV](https://github.com/PyAV-Org/PyAV), [ONNX Runtime](https://onnxruntime.ai/), [NumPy](https://numpy.org/) e [keyring](https://github.com/jaraco/keyring)

Yoosee, Gwell, iCSee, XMEye e Windows são marcas dos seus donos, citadas só para dizer com o que o programa funciona.

## Contato

Dúvidas, ideias e problemas: abra uma [issue](../../issues).
