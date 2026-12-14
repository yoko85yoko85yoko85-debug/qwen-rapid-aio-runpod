# Rapid Studio • Pod / RunPod Serverless

個人用の画像編集アプリです。元画像が必須です。1枚目を編集し、2〜3枚目は参照に使います。選択後の並びを確認してください。指定サイズでは中央を切り抜きます。入力は長辺2048px以内のJPEGに変換されます。複数枚はシードを1ずつ増やして順番に処理します。日本語の自動翻訳はありません。

## 1. 手元のPCで起動

ZIPを展開し、rapid フォルダ内で実行します。Python 3.11以上を推奨します。接続先は使う方だけ設定しても動きます。キーはチャットやGitに貼り付けないでください。

### Windows PowerShell

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:POD_URL = 'http://127.0.0.1:8188'
$env:RUNPOD_ENDPOINT_ID = Read-Host 'Endpoint ID'
$env:RUNPOD_API_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'API key' -AsSecureString)).Password
.\.venv\Scripts\python.exe studio.py
```

### macOS / Linux（bash）

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
export POD_URL=http://127.0.0.1:8188
read -rp 'Endpoint ID: ' RUNPOD_ENDPOINT_ID
read -rsp 'API key: ' RUNPOD_API_KEY
export RUNPOD_ENDPOINT_ID RUNPOD_API_KEY
.venv/bin/python studio.py
```

ブラウザで http://127.0.0.1:7860 を開きます。右上のメニューには設定済みの接続先だけが表示されます。設定変更時はアプリを再起動してください。接続確認は生成時に行います。履歴は再読み込みで消えるのでPNGを保存してください。ローカル専用で、外部公開用のユーザー認証はありません。

## 2. 通常Pod

既存の install.sh は変更していません。すでに起動中なら再インストール不要です。元の curl コマンドもそのまま利用できます。新規Podではリポジトリ直下の install.sh をPodに置き、bash install.sh で起動できます。再実行時には既存ComfyUIが停止する場合があります。

手元のPCからPodのSSH over TCPで転送する例です。PORTとHOSTはRunPodのConnect画面で示されるSSHポートとホストに置き換え、必要なら鍵の指定を加えます。接続は開いたままにしてください。

```bash
ssh -N -L 8188:127.0.0.1:8188 -p PORT root@HOST
```

この場合は上のPOD_URLを使います。認証付きHTTPSのComfyUIを使う場合はAPIのベースURLに変更し、必要ならPOD_AUTHORIZATIONにAuthorizationヘッダーの値全体を設定します。ComfyUIを無認証で公開しないでください。Podの入出力ファイルはPodに残ります。通常Podの停止は別途必要です。

## 3. Serverless

1. Network Volumeに空き35GB以上を用意し、同一データセンターの準備用Podにマウントします。Podでのマウント先が /workspace の場合、rapid フォルダをPodにコピーし、その中で次を実行します。

   ```bash
   python3 serverless/models.py /workspace/rapid
   ```

   約26.6GBのモデル3点をダウンロードし、SHA256を検証します。中断時は再実行できます。専用ディレクトリを使用してください。同名で内容の違うファイルは置き換えられます。完了したら準備用Podを停止できます。

2. Dockerが動くPCで、rapid フォルダからビルドします。YOUR_ACCOUNTを自分のDocker Hubアカウントに置き換えます。初回は非公開リポジトリを推奨します。

   ```bash
   docker login
   docker buildx build --platform linux/amd64 -f serverless/Dockerfile -t YOUR_ACCOUNT/rapid-worker:v1 --push .
   ```

3. RunPodでQueueベースのServerless Endpointを作り、そのイメージを指定します。非公開の場合はレジストリ認証も設定します。同じNetwork Volumeを /runpod-volume に接続し、/runpod-volume/rapid/models の下に unet、text_encoders、vae が見えるようにします。起動コマンドはイメージ既定のままにします。
4. 初期候補はVRAM 48GB、Active Workers 0、Max Workers 1、Idle Timeout 30秒、実行タイムアウト1500秒、ワーカー内同時実行数1です。GPU・ストレージの料金とリージョンを確認してください。初回起動には時間がかかります。
5. Endpoint IDと対象を絞ったRunPod APIキーを手順1で設定し、Serverlessを選びます。最初は画像1枚、出力1枚、6ステップで確認します。失敗時はRunPodのログ、モデルの配置、GPUメモリを確認してください。通信が切れてもジョブが継続する場合があるため再送前に状態を確認してください。

## 動作確認と注意

- python test_studio.py で模擬APIを使ったテストを実行できます。
- ワーカーはビルド時のComfyUIとComfyUI-GGUFを取得します。実機で動作確認後はイメージのダイジェストを固定してください。
- 画像と指示は選択した処理先に送信されます。Serverlessのジョブ履歴にはサービス側の保持条件が適用されます。アプリが返すPNGはメタデータを除いて再保存します。
- 元プロジェクト https://github.com/yoko85yoko85yoko85-debug/qwen-rapid-aio-runpod の install.sh からモデル取得部分を抽出しました。利用・再配布前に元プロジェクト、モデル、依存ソフトの利用条件を確認してください。
