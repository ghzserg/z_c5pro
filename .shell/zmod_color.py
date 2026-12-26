import os
import re
import json
import requests
import logging
import subprocess
import shutil
import threading
import time

FFCONFIG='/usr/data/firmwareRes/config/'
FILE_CONFIG='/usr/data/config/mod_data/file.json'
TYPECONFIG='/usr/data/config/mod_data/filament.json'
FILAMENT_BACKUP='/usr/data/config/mod_data/filament_colors.backup.json'
MAX_COLOR=98
THROTTLE_LINES = 32     # в циклах по строкам файла проверять время (zmod._throttle) раз в N строк
SKIP_LINE_FIRST_CHARS = frozenset('GMXYZEFgmxyzef')

NO_EXCLUDE_FIELDS = ['temp', 'temp_manual', 'temp_wait']

def atomic_write(path, text):
    path = os.path.realpath(path)
    directory = os.path.dirname(path) or '.'
    tmp_path = path + '.tmp'
    try:
        with open(tmp_path, 'w', encoding='utf-8') as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        try:
            shutil.copymode(path, tmp_path)
        except OSError:
            pass
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise
    try:
        dir_fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except OSError:
        pass

DEFAULT_FILAMENT_SETTINGS = {
    "temp": 220,                        # Температура продувки перед печатью (базовая)
    "temp_manual": 250,                 # Температура продувки в ручном режиме
    "temp_wait": 120,                   # Температура простоя
    "filament_tube_length": 295,        # Длина загрузки
    "filament_drop_length": 50,         # Длина продувки перед печатью
    "filament_full_length": 600.0,      # Длина трубки, столько будет печать после окончания филамента
    "trash_x": 275.0,                   # Координата корзины
    "trash_y": 254.0,
    "trash_z": 10.0,
    "wiper_x": 266.50,                  # Координаты места для очистки сопла
    "wiper_y": 13.80,
    "wiper_z": 1,
    "fan_speed": 255.0                  # Скорость работы вентилятора при остывании
}

TRANSLATIONS = {
    'ru': {
        'auto_assign_no_color_match': "Автоназначение: Не удалось подобрать цвет для {}",
        'auto_assign_no_material_match': "Автоназначение: Не удалось подобрать материал для {}",
        'auto_assign_success': "Автоназначение: {} назначен слоту {}",
        'auto_assign_weak_match': "Автоназначение: {} назначен слоту {}, слабое совпадение",
        'auto_select_colors': "Автовыбор цветов",
        'cancel': "Отмена",
        'change_color': "Сменить цвет",
        'change_type': "Сменить тип",
        'config_error': "!! Ошибка смены цвета / типа\n{}",
        'config_success': "Настройки сохранены",
        'error_auto_assign_result': "Ошибка автоназначения катушек, код возврата {}",
        'error_color_or_type': "Укажите HEX или TYPE",
        'error_leveling': "Неверный LEVELING: {}. Допустимо: 0 или 1",
        'error_autopa': "Неверный AUTOPA: {}. Допустимо: 0 или 1",
        'error_napr': "Недопустимое направление (0-1)",
        'error_no_filename': "Не указано имя файла (FILENAME).",
        'error_slot': "Неверный SLOT. Допустимые: 1-4",
        'error_tool': "Неверный T{}: {}. Допустимо: 1-4",
        'error_type': "Неверный тип материала: {}. Допустимо: {}",
        'hide_color_selection': "Скрыть выбор цвета",
        'load': "Загрузить",
        'no_prepared_data_scanning': "Подготовленные данные о цвете не найдены. Сканирование файла",
        'no_response': "!! Нет ответа от принтера. Настройте на родном экране принтера: \"Настройки\" -> \"WiFi\" -> \"Сетевой режим\" -> \"Только локальные сети\"\n{}",
        'printing_error': "!! Ошибка печати файла\n{}",
        'prompt_choose': "Выберите катушку для изменения",
        'prompt_leveling_off': "Без замера",
        'prompt_leveling_on': "Замер стола",
        'prompt_map_color': "Сопоставьте цвет из файла с катушкой",
        'prompt_material': "Загруженный материал",
        'remove_from_extruder': "Извлечь из экструдера",
        'reset_colors': "Сбросить цвета",
        'select_action': "Выберите действие",
        'select_color': "Выберите цвет",
        'select_type': "Выберите тип материала",
        'send_print': "Отправить на печать",
        'spool_info': "Катушка {}: {}/{}",
        'grab': "Взять",
        'plate': "Плата {}/{}"
    },
    'en': {
        'auto_assign_no_color_match': "Auto-assignment: Couldn't match color for {}",
        'auto_assign_no_material_match': "Auto-assignment: Couldn't match material for {}",
        'auto_assign_success': "Auto-assignment: {} matched to slot {}",
        'auto_assign_weak_match': "Auto-assignment: {} matched to slot {}, weak match",
        'auto_select_colors': "Auto select colors",
        'cancel': "Cancel",
        'change_color': "Change color",
        'change_type': "Change type",
        'config_error': "!! Error changing color/type\n{}",
        'config_success': "Settings saved",
        'error_auto_assign_result': "Spool auto-assignment failed, return code {}",
        'error_color_or_type': "Specify HEX or TYPE",
        'error_leveling': "Invalid LEVELING: {}. Valid: 0 or 1",
        'error_autopa': "Invalid autopa: {}. Valid: 0 or 1",
        'error_napr': "Invalid direction (0-1)",
        'error_no_filename': "Missing FILENAME parameter",
        'error_slot': "Invalid SLOT. Valid: 1-4",
        'error_tool': "Invalid T{}: {}. Valid: 1-4",
        'error_type': "Invalid material type: {}. Valid: {}",
        'hide_color_selection': "Hide color selection",
        'load': "Load",
        'no_prepared_data_scanning': "Pre-prepared color data not found. Scanning file",
        'no_response': "!! No response from printer. Configure via the printer screen menu: \"Settings\" -> \"WiFi\" -> \"Network Mode\" -> \"Local Only\"\n{}",
        'printing_error': "!! File printing error\n{}",
        'prompt_choose': "Select a spool to modify",
        'prompt_leveling_off': "Leveling Off",
        'prompt_leveling_on': "Leveling On",
        'prompt_map_color': "Map file color to spool",
        'prompt_material': "Select print materials",
        'remove_from_extruder': "Remove from extruder",
        'reset_colors': "Reset colors",
        'select_action': "Select action",
        'select_color': "Select color",
        'select_type': "Select material type",
        'send_print': "Start print",
        'spool_info': "Spool {}: {}/{}",
        'grab': "Grab",
        'plate': "Plate {}/{}"
    },
    'de': {
        'auto_assign_no_color_match': "Autozuweisung: Farbe für {} nicht gefunden",
        'auto_assign_no_material_match': "Autozuweisung: Material für {} nicht gefunden",
        'auto_assign_success': "Autozuweisung: {} dem Slot {} zugewiesen",
        'auto_assign_weak_match': "Autozuweisung: {} dem Slot {} zugewiesen, schwache Übereinstimmung",
        'auto_select_colors': "Farben auto-wählen",
        'cancel': "Abbrechen",
        'change_color': "Farbe ändern",
        'change_type': "Typ ändern",
        'config_error': "!! Fehler beim Ändern von Farbe/Typ\n{}",
        'config_success': "Einstellungen gespeichert",
        'error_auto_assign_result': "Spulenzuweisung fehlgeschlagen, Rückgabecode {}",
        'error_color_or_type': "Geben Sie HEX oder TYP an",
        'error_leveling': "Ungültiges LEVELING: {}. Erlaubt: 0 oder 1",
        'error_autopa': "Ungültiges autopa: {}. Erlaubt: 0 oder 1",
        'error_napr': "Ungültige Richtung (0-1)",
        'error_no_filename': "Dateiname nicht angegeben (FILENAME)",
        'error_slot': "Ungültiger SLOT. Erlaubt: 1-4",
        'error_tool': "Ungültiges T{}: {}. Erlaubt: 1-4",
        'error_type': "Ungültiger Materialtyp: {}. Erlaubt: {}",
        'hide_color_selection': "Farbauswahl ausblenden",
        'load': "Laden",
        'no_prepared_data_scanning': "Vorbereitete Farbdaten nicht gefunden. Datei wird gescannt",
        'no_response': "!! Keine Antwort vom Drucker. Gehen Sie im Bildschirmmenü des Druckers zu: \"Einstellungen\" -> \"WLAN\" -> \"Netzwerkmodus\" -> \"Nur lokal\"\n{}",
        'printing_error': "!! Fehler beim Drucken der Datei\n{}",
        'prompt_choose': "Wählen Sie eine Spule zum Ändern",
        'prompt_leveling_off': "Drucken ohne Bett-Nivellierung",
        'prompt_leveling_on': "Drucken mit Bett-Nivellierung",
        'prompt_map_color': "Farbe aus Datei einer Spule zuordnen",
        'prompt_material': "Geladenes Material",
        'remove_from_extruder': "Vom Extruder entfernen",
        'reset_colors': "Farben zurücksetzen",
        'select_action': "Aktion auswählen",
        'select_color': "Farbe auswählen",
        'select_type': "Materialtyp auswählen",
        'send_print': "Druck starten",
        'spool_info': "Spule {}: {}/{}",
        'grab': "Greifen",
        'plate': "Platte {}/{}"
    },
    'fr': {
        'auto_assign_no_color_match': "Assignation auto : Impossible de faire correspondre la couleur pour {}",
        'auto_assign_no_material_match': "Assignation auto : Impossible de faire correspondre le matériau pour {}",
        'auto_assign_success': "Assignation auto : {} associé au slot {}",
        'auto_assign_weak_match': "Assignation auto : {} associé au slot {}, correspondance faible",
        'auto_select_colors': "Sélection auto couleurs",
        'cancel': "Annuler",
        'change_color': "Changer la couleur",
        'change_type': "Changer le type",
        'config_error': "!! Erreur lors du changement de couleur/type\n{}",
        'config_success': "Paramètres enregistrés",
        'error_auto_assign_result': "Échec de l'assignation auto des bobines, code {}",
        'error_color_or_type': "Indiquez HEX ou TYPE",
        'error_leveling': "LEVELING invalide: {}. Autorisé: 0 ou 1",
        'error_autopa': "autopa invalide: {}. Autorisé: 0 ou 1",
        'error_napr': "Direction invalide (0-1)",
        'error_no_filename': "Nom de fichier non spécifié (FILENAME)",
        'error_slot': "Emplacement SLOT invalide. Autorisé: 1-4",
        'error_tool': "Outil T{} invalide: {}. Autorisé: 1-4",
        'error_type': "Type de matériau invalide: {}. Autorisé: {}",
        'hide_color_selection': "Masquer la sélection des couleurs",
        'load': "Charger",
        'no_prepared_data_scanning': "Données de couleur préparées non trouvées. Scan du fichier",
        'no_response': "!! Aucune réponse de l'imprimante. Configurez via : \"Paramètres\" -> \"WiFi\" -> \"Mode réseau\" -> \"Réseau local uniquement\"\n{}",
        'printing_error': "!! Erreur d'impression du fichier\n{}",
        'prompt_choose': "Sélectionnez une bobine à modifier",
        'prompt_leveling_off': "Imprimer sans nivellement du lit",
        'prompt_leveling_on': "Imprimer avec nivellement du lit",
        'prompt_map_color': "Associer la couleur du fichier à une bobine",
        'prompt_material': "Matériau chargé",
        'remove_from_extruder': "Retirer de l'extrudeuse",
        'reset_colors': "Réinitialiser les couleurs",
        'select_action': "Sélectionner une action",
        'select_color': "Sélectionner une couleur",
        'select_type': "Sélectionner un type de matériau",
        'send_print': "Démarrer l'impression",
        'spool_info': "Bobine {}: {}/{}",
        'grab': "Saisir",
        'plate': "Plaque {}/{}"
    },
    'it': {
        'auto_assign_no_color_match': "Assegnazione auto: Impossibile abbinare il colore per {}",
        'auto_assign_no_material_match': "Assegnazione auto: Impossibile abbinare il materiale per {}",
        'auto_assign_success': "Assegnazione auto: {} abbinato allo slot {}",
        'auto_assign_weak_match': "Assegnazione auto: {} abbinato allo slot {}, corrispondenza debole",
        'auto_select_colors': "Selezione auto colori",
        'cancel': "Annulla",
        'change_color': "Cambia colore",
        'change_type': "Cambia tipo",
        'config_error': "!! Errore durante la modifica di colore/tipo\n{}",
        'config_success': "Impostazioni salvate",
        'error_auto_assign_result': "Assegnazione auto bobine fallita, codice di ritorno {}",
        'error_color_or_type': "Specificare HEX o TYPE",
        'error_leveling': "LEVELING non valido: {}. Consentiti: 0 o 1",
        'error_autopa': "autopa non valido: {}. Consentiti: 0 o 1",
        'error_napr': "Direzione non valida (0-1)",
        'error_no_filename': "Nome file non specificato (FILENAME)",
        'error_slot': "Slot non valido. Consentiti: 1-4",
        'error_tool': "Strumento T{} non valido: {}. Consentiti: 1-4",
        'error_type': "Tipo di materiale non valido: {}. Consentiti: {}",
        'hide_color_selection': "Nascondi selezione colore",
        'load': "Carica",
        'no_prepared_data_scanning': "Dati colore preparati non trovati. Scansione del file",
        'no_response': "!! Nessuna risposta dalla stampante. Configura tramite: \"Impostazioni\" -> \"WiFi\" -> \"Modalità rete\" -> \"Solo locale\"\n{}",
        'printing_error': "!! Errore di stampa del file\n{}",
        'prompt_choose': "Seleziona una bobina da modificare",
        'prompt_leveling_off': "Stampa senza livellamento del letto",
        'prompt_leveling_on': "Stampa con livellamento del letto",
        'prompt_map_color': "Associa il colore del file alla bobina",
        'prompt_material': "Materiale caricato",
        'remove_from_extruder': "Rimuovere dall'estrusore",
        'reset_colors': "Reimposta colori",
        'select_action': "Seleziona azione",
        'select_color': "Seleziona colore",
        'select_type': "Seleziona tipo di materiale",
        'send_print': "Avvia stampa",
        'spool_info': "Bobina {}: {}/{}",
        'grab': "Prendi",
        'plate': "Piatto {}/{}"
    },
    'es': {
        'auto_assign_no_color_match': "Asignación auto: No se pudo encontrar el color para {}",
        'auto_assign_no_material_match': "Asignación auto: No se pudo encontrar material para {}",
        'auto_assign_success': "Asignación auto: {} asignado a ranura {}",
        'auto_assign_weak_match': "Asignación auto: {} asignado a ranura {}, coincidencia débil",
        'auto_select_colors': "Selección auto colores",
        'cancel': "Cancelar",
        'change_color': "Cambiar color",
        'change_type': "Cambiar tipo",
        'config_error': "!! Error al cambiar color/tipo\n{}",
        'config_success': "Configuración guardada",
        'error_auto_assign_result': "Fallo en asignación auto de bobinas, código {}",
        'error_color_or_type': "Especifique HEX o TYPE",
        'error_leveling': "LEVELING inválido: {}. Permitido: 0 o 1",
        'error_autopa': "autopa inválido: {}. Permitido: 0 o 1",
        'error_napr': "Dirección inválida (0-1)",
        'error_no_filename': "Nombre de archivo no especificado (FILENAME)",
        'error_slot': "Ranura SLOT inválida. Permitidas: 1-4",
        'error_tool': "Herramienta T{} inválida: {}. Permitidas: 1-4",
        'error_type': "Tipo de material inválido: {}. Permitidos: {}",
        'hide_color_selection': "Ocultar selección de color",
        'load': "Cargar",
        'no_prepared_data_scanning': "Datos de color preparados no encontrados. Escaneando archivo",
        'no_response': "!! Sin respuesta de la impresora. Configure en: \"Ajustes\" -> \"WiFi\" -> \"Modo de red\" -> \"Solo local\"\n{}",
        'printing_error': "!! Error al imprimir el archivo\n{}",
        'prompt_choose': "Seleccione un carrete para modificar",
        'prompt_leveling_off': "Imprimir sin nivelación de cama",
        'prompt_leveling_on': "Imprimir con nivelación de cama",
        'prompt_map_color': "Mapear color del archivo al carrete",
        'prompt_material': "Material cargado",
        'remove_from_extruder': "Extraer del extrusor",
        'reset_colors': "Restablecer colores",
        'select_action': "Seleccionar acción",
        'select_color': "Seleccionar color",
        'select_type': "Seleccionar tipo de material",
        'send_print': "Iniciar impresión",
        'spool_info': "Carrete {}: {}/{}",
        'grab': "Tomar",
        'plate': "Placa {}/{}"
    },
    'zh': {
        'auto_assign_no_color_match': "自动分配：无法匹配颜色 {}",
        'auto_assign_no_material_match': "自动分配：无法匹配材料 {}",
        'auto_assign_success': "自动分配：{} 已匹配至槽位 {}",
        'auto_assign_weak_match': "自动分配：{} 已匹配至槽位 {}，弱匹配",
        'auto_select_colors': "自动选择颜色",
        'cancel': "取消",
        'change_color': "更改颜色",
        'change_type': "更改类型",
        'config_error': "!! 颜色/类型更改错误\n{}",
        'config_success': "设置已保存",
        'error_auto_assign_result': "料盘自动分配失败，返回代码 {}",
        'error_color_or_type': "请指定HEX或TYPE",
        'error_leveling': "无效的LEVELING: {}。允许值：0或1",
        'error_autopa': "无效的autopa: {}。允许值：0或1",
        'error_napr': "方向无效（0-1）",
        'error_no_filename': "未指定文件名（FILENAME）",
        'error_slot': "无效的SLOT。允许值：1-4",
        'error_tool': "无效的T{}: {}。允许值：1-4",
        'error_type': "无效的材料类型: {}。允许值：{}",
        'hide_color_selection': "隐藏颜色选择",
        'load': "加载",
        'no_prepared_data_scanning': "未找到预设颜色数据。正在扫描文件",
        'no_response': "!! 打印机无响应。请通过以下方式配置：\"设置\" -> \"WiFi\" -> \"网络模式\" -> \"仅本地网络\"\n{}",
        'printing_error': "!! 文件打印错误\n{}",
        'prompt_choose': "选择要修改的线轴",
        'prompt_leveling_off': "不使用调平打印",
        'prompt_leveling_on': "使用调平打印",
        'prompt_map_color': "将文件颜色映射到线轴",
        'prompt_material': "已加载材料",
        'remove_from_extruder': "从挤出机中取出",
        'reset_colors': "重置颜色",
        'select_action': "选择操作",
        'select_color': "选择颜色",
        'select_type': "选择材料类型",
        'send_print': "开始打印",
        'spool_info': "线轴{}: {}/{}",
        'grab': "抓取",
        'plate': "盘 {}/{}"
    },
    'ja': {
        'auto_assign_no_color_match': "自動割当：{}の色が一致しません",
        'auto_assign_no_material_match': "自動割当：{}の材質が一致しません",
        'auto_assign_success': "自動割当：{}をスロット{}に割り当てました",
        'auto_assign_weak_match': "自動割当：{}をスロット{}に割り当てました（不完全な一致）",
        'auto_select_colors': "色を自動選択",
        'cancel': "キャンセル",
        'change_color': "色を変更",
        'change_type': "タイプを変更",
        'config_error': "!! 色/タイプ変更エラー\n{}",
        'config_success': "設定が保存されました",
        'error_auto_assign_result': "スプールの自動割当に失敗しました。リターンコード {}",
        'error_color_or_type': "HEXまたはTYPEを指定してください",
        'error_leveling': "無効なLEVELING: {}。0または1のみ有効",
        'error_autopa': "無効なautopa: {}。0または1のみ有効",
        'error_napr': "方向が無効です（0-1）",
        'error_no_filename': "ファイル名が指定されていません（FILENAME）",
        'error_slot': "無効なSLOTです。1-4が有効",
        'error_tool': "無効なT{}: {}。1-4が有効",
        'error_type': "無効な材料タイプ: {}。有効なタイプ：{}",
        'hide_color_selection': "カラー選択を非表示",
        'load': "読み込む",
        'no_prepared_data_scanning': "事前準備されたカラーデータが見つかりません。ファイルをスキャン中",
        'no_response': "!! プリンターから応答なし。設定方法：\"設定\" -> \"WiFi\" -> \"ネットワークモード\" -> \"ローカルのみ\"\n{}",
        'printing_error': "!! ファイル印刷エラー\n{}",
        'prompt_choose': "変更するスプールを選択",
        'prompt_leveling_off': "ベッドレベリングなしで印刷",
        'prompt_leveling_on': "ベッドレベリングを使用して印刷",
        'prompt_map_color': "ファイルの色をスプールにマッピング",
        'prompt_material': "読み込まれた材料",
        'remove_from_extruder': "エクストルーダーから取り出す",
        'reset_colors': "色をリセット",
        'select_action': "操作を選択",
        'select_color': "色を選択",
        'select_type': "材料タイプを選択",
        'send_print': "印刷を開始",
        'spool_info': "スプール{}: {}/{}",
        'grab': "掴む",
        'plate': "プレート {}/{}"
    },
    'ko': {
        'auto_assign_no_color_match': "자동 할당: {}에 대한 색상을 찾을 수 없습니다",
        'auto_assign_no_material_match': "자동 할당: {}에 대한 재질을 찾을 수 없습니다",
        'auto_assign_success': "자동 할당: {}이 슬롯 {}에 매치됨",
        'auto_assign_weak_match': "자동 할당: {}이 슬롯 {}에 매치됨, 부분 일치",
        'auto_select_colors': "색상 자동 선택",
        'cancel': "취소",
        'change_color': "색상 변경",
        'change_type': "유형 변경",
        'config_error': "!! 색상/유형 변경 오류\n{}",
        'config_success': "설정이 저장되었습니다",
        'error_auto_assign_result': "스풀 자동 할당 실패, 반환 코드 {}",
        'error_color_or_type': "HEX 또는 TYPE을 지정하세요",
        'error_leveling': "잘못된 LEVELING: {}. 0 또는 1만 허용",
        'error_autopa': "잘못된 autopa: {}. 0 또는 1만 허용",
        'error_napr': "방향이 잘못되었습니다 (0-1)",
        'error_no_filename': "파일 이름이 지정되지 않음 (FILENAME)",
        'error_slot': "잘못된 SLOT. 1-4만 허용",
        'error_tool': "잘못된 T{}: {}. 1-4만 허용",
        'error_type': "잘못된 재료 유형: {}. 허용된 유형: {}",
        'hide_color_selection': "색상 선택 숨기기",
        'load': "로드",
        'no_prepared_data_scanning': "사전 준비된 색상 데이터를 찾을 수 없습니다. 파일을 스캔하는 중",
        'no_response': "!! 프린터 응답 없음. 설정 방법: \"설정\" -> \"WiFi\" -> \"네트워크 모드\" -> \"로컬 전용\"\n{}",
        'printing_error': "!! 파일 인쇄 오류\n{}",
        'prompt_choose': "수정할 스풀 선택",
        'prompt_leveling_off': "레벨링 없이 인쇄",
        'prompt_leveling_on': "레벨링으로 인쇄",
        'prompt_map_color': "파일 색상을 스풀에 매핑",
        'prompt_material': "로드된 재료",
        'remove_from_extruder': "익스트루더에서 제거",
        'reset_colors': "색상 초기화",
        'select_action': "작업 선택",
        'select_color': "색상 선택",
        'select_type': "재료 유형 선택",
        'send_print': "인쇄 시작",
        'spool_info': "스풀 {}: {}/{}",
        'grab': "잡기",
        'plate': "플레이트 {}/{}"
    },
    'pt': {
        'auto_assign_no_color_match': "Atribuição auto: Não foi possível corresponder a cor para {}",
        'auto_assign_no_material_match': "Atribuição auto: Não foi possível corresponder o material para {}",
        'auto_assign_success': "Atribuição auto: {} correspondido ao slot {}",
        'auto_assign_weak_match': "Atribuição auto: {} correspondido ao slot {}, correspondência fraca",
        'auto_select_colors': "Seleção auto de cores",
        'cancel': "Cancelar",
        'change_color': "Alterar cor",
        'change_type': "Alterar tipo",
        'config_error': "!! Erro ao alterar cor/tipo\n{}",
        'config_success': "Configurações salvas",
        'error_auto_assign_result': "Falha na atribuição auto de carretel, código de retorno {}",
        'error_color_or_type': "Especifique HEX ou TIPO",
        'error_leveling': "LEVELING inválido: {}. Válido: 0 ou 1",
        'error_autopa': "AUTOPA inválido: {}. Válido: 0 ou 1",
        'error_napr': "Direção inválida (0-1)",
        'error_no_filename': "Parâmetro NOME_DO_ARQUIVO faltando",
        'error_slot': "SLOT inválido. Válido: 1-4",
        'error_tool': "T{} inválido: {}. Válido: 1-4",
        'error_type': "Tipo de material inválido: {}. Válido: {}",
        'hide_color_selection': "Ocultar seleção de cores",
        'load': "Carregar",
        'no_prepared_data_scanning': "Dados de cores preparados não encontrados. Escaneando arquivo",
        'no_response': "!! Sem resposta da impressora. Configure via: \"Configurações\" -> \"WiFi\" -> \"Modo de Rede\" -> \"Apenas Local\"\n{}",
        'printing_error': "!! Erro na impressão do arquivo\n{}",
        'prompt_choose': "Selecione uma bobina para modificar",
        'prompt_leveling_off': "Imprimir sem nivelamento da mesa",
        'prompt_leveling_on': "Imprimir com nivelamento da mesa",
        'prompt_map_color': "Mapear cor do arquivo para bobina",
        'prompt_material': "Material carregado",
        'remove_from_extruder': "Remover da extrusora",
        'reset_colors': "Redefinir cores",
        'select_action': "Selecionar ação",
        'select_color': "Selecionar cor",
        'select_type': "Selecionar tipo de material",
        'send_print': "Iniciar impressão",
        'spool_info': "Bobina {}: {}/{}",
        'grab': "Pegar",
        'plate': "Placa {}/{}"
    },
    "cs": {
        'auto_assign_no_color_match': "Auto-přiřazení: Nepodařilo se shodovat barvu pro {}",
        'auto_assign_no_material_match': "Auto-přiřazení: Nepodařilo se shodovat materiál pro {}",
        'auto_assign_success': "Auto-přiřazení: {} přiřazeno k slotu {}",
        'auto_assign_weak_match': "Auto-přiřazení: {} přiřazeno k slotu {}, slabá shoda",
        'auto_select_colors': "Automatický výběr barev",
        "cancel": "Zrušit",
        "change_color": "Změnit barvu",
        "change_type": "Změnit typ",
        "config_error": "!! Chyba při změně barvy / typu\n{}",
        "config_success": "Nastavení uložena",
        'error_auto_assign_result': "Automatické přiřazení cívky selhalo, návratový kód {}",
        "error_color_or_type": "Zadejte HEX nebo TYP",
        "error_leveling": "Neplatný LEVELING: {}. Povoleno: 0 nebo 1",
        "error_autopa": "Neplatný autopa: {}. Povoleno: 0 nebo 1",
        "error_napr": "Nepovolený směr (0–1)",
        "error_no_filename": "Není zadán název souboru (FILENAME).",
        "error_slot": "Neplatný SLOT. Povolené: 1–4",
        "error_tool": "Neplatný T{}: {}. Povoleno: 1–4",
        "error_type": "Neplatný typ materiálu: {}. Povoleno: {}",
        'hide_color_selection': "Skrýt výběr barev",
        "load": "Zavést",
        'no_prepared_data_scanning': "Předpřipravená barevná data nebyla nalezena. Skenování souboru",
        "no_response": "!! Tiskárna neodpovídá. Nastavte tiskárnu: „Nastavení“ → „WiFi“ → „Síťový režim“ → „Pouze místní sítě“\n{}",
        "printing_error": "!! Chyba tisku souboru\n{}",
        "prompt_choose": "Vyberte cívku ke změně",
        "prompt_leveling_off": "Tisk bez mapy podložky",
        "prompt_leveling_on": "Tisk s mapou podložky",
        "prompt_map_color": "Přiřaďte barvu ze souboru k cívce",
        "prompt_material": "Nahraný materiál",
        'remove_from_extruder': "Vyjmout z extruderu",
        "reset_colors": "Obnovit barvy",
        "select_action": "Vyberte akci",
        "select_color": "Vyberte barvu",
        "select_type": "Vyberte typ materiálu",
        "send_print": "Odeslat k tisku",
        "spool_info": "Cívka {}: {}/{}",
        'grab': "Uchopit",
        'plate': "Deska {}/{}"
    },
    'tr': {
        'auto_assign_no_color_match': "Otomatik atama: {} için renk eşleşmedi",
        'auto_assign_no_material_match': "Otomatik atama: {} için malzeme eşleşmedi",
        'auto_assign_success': "Otomatik atama: {} yuva {} ile eşleşti",
        'auto_assign_weak_match': "Otomatik atama: {} yuva {} ile eşleşti, zayıf eşleşme",
        'auto_select_colors': "Renkleri otomatik seç",
        'cancel': "İptal",
        'change_color': "Rengi değiştir",
        'change_type': "Türü değiştir",
        'config_error': "!! Renk/tür değiştirme hatası\n{}",
        'config_success': "Ayarlar kaydedildi",
        'error_auto_assign_result': "Makara otomatik atama hatası, dönüş kodu {}",
        'error_color_or_type': "HEX veya TÜR belirtin",
        'error_leveling': "Geçersiz LEVELING: {}. Geçerli: 0 veya 1",
        'error_autopa': "Geçersiz AUTOPA: {}. Geçerli: 0 veya 1",
        'error_napr': "Geçersiz yön (0-1)",
        'error_no_filename': "DOSYA_ADI parametresi eksik",
        'error_slot': "Geçersiz YUVAL. Geçerli: 1-4",
        'error_tool': "Geçersiz T{}: {}. Geçerli: 1-4",
        'error_type': "Geçersiz malzeme türü: {}. Geçerli: {}",
        'hide_color_selection': "Renk seçimini gizle",
        'load': "Yükle",
        'no_prepared_data_scanning': "Önceden hazırlanmış renk verisi bulunamadı. Dosya taranıyor",
        'no_response': "!! Yazıcıdan yanıt alınamadı. Şu yolla yapılandırın: \"Ayarlar\" -> \"WiFi\" -> \"Ağ Modu\" -> \"Sadece Yerel\"\n{}",
        'printing_error': "!! Dosya yazdırma hatası\n{}",
        'prompt_choose': "Değiştirmek için bir makara seçin",
        'prompt_leveling_off': "Seviyeleme Kapalı",
        'prompt_leveling_on': "Seviyeleme Açık",
        'prompt_map_color': "Dosya rengini makarayla eşleştir",
        'prompt_material': "Yüklü malzeme",
        'remove_from_extruder': "Ekstruderden çıkar",
        'reset_colors': "Renkleri sıfırla",
        'select_action': "Bir işlem seçin",
        'select_color': "Renk seçin",
        'select_type': "Malzeme türünü seçin",
        'send_print': "Yazdırmayı başlat",
        'spool_info': "Makaradaki {}: {}/{}",
        'grab': "Yakala",
        'plate': "Plaka {}/{}"
    }
}

AUTO_ASSIGN_ANY_SUCCESS =       1 << 0 # Some success occurred (complete success if no other flags). If absent, the original tool data is unmodified.
AUTO_ASSIGN_MATERIAL_FAILURE =  1 << 1 # At least one material could not be matched (either due to missing file data or no matching material loaded)
AUTO_ASSIGN_COLOR_FAILURE =     1 << 2 # At least one color could not be matched (due to missing file data, or no materials loaded at all)
AUTO_ASSIGN_COLOR_WEAK =        1 << 3 # At least one matched color is only a "weak" match
AUTO_ASSIGN_DUPLICATE =         1 << 4 # Two (or more) colors are matched to the same slot

#AUTO_ASSIGN_WEAK_COLOR_CUTOFF = (63 ** 2) * 3 # If the squares of each components difference added together, exceed this, it's considered a weak match
AUTO_ASSIGN_WEAK_COLOR_CUTOFF =  15.0

class zmod_color:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.color_limit = 4
        self.file_colors = []
        self.file_plates = [1]      # Нарезанные платы 3mf; для обычного gcode [1]
        self.file_colors_key = None # (файл, плата, mtime), для которых посчитан file_colors

        self.saved_extruder = -1
        self.saved_temperature = 0.0

        self.active_tool_id = -2
        self.dock_calibration_tool = None
        self.physical_pa = [99.0, 99.0, 99.0, 99.0]     # PA физических экструдеров
        self.pa_min   = config.getfloat('pa_min',   0.010, minval=0.01)
        self.pa_max   = config.getfloat('pa_max',   0.040, minval=0.02, maxval=0.100)
        self.pa_count = config.getint('pa_count',   3,     minval=1, maxval=10)
        if self.pa_max < self.pa_min:
            raise config.error(
                f"zmod_color: pa_max ({self.pa_max}) must be >= pa_min ({self.pa_min})")

        self.display = config.getboolean('display', True)
        self.orca_lanes = config.getboolean('orca_lanes', True)
        self.lang = 'en'
        self.plate_z = config.getfloat('plate_z', 0.061)        # Толщина платы по Z
        self.retry = config.getint('retry', 5)        # Сколько делать повторов при ошибке
        self.t_accel = config.getfloat('t_accel', 8000.0, above=0.0)
        self.t_end_accel = config.getfloat('t_end_accel', 20000.0, above=0.0)
        self.t_travel_speed = config.getfloat('t_travel_speed', 500.0, above=0.0)
        self.t_dock_speed = config.getfloat('t_dock_speed', 90.0, above=0.0)
        self.t_undock_speed = config.getfloat('t_undock_speed', 80.0, above=0.0)
        self.t_grab_exit_speed = config.getfloat('t_grab_exit_speed', 25.0, above=0.0)
        # Макрос _B_CHANGE_FILAMENT читает скорость из printer.configfile.settings.
        config.getfloat('t_return_speed', 500.0, above=0.0)

        # Порядок ключей = индексы exN_filament_type родного экрана C5.
        temp_defaults = {
            "PLA":      {"temp": 220, "temp_manual": 250, "temp_wait": 120},
            "PETG":     {"temp": 240, "temp_manual": 270, "temp_wait": 140},
            "PLA-CF":   {"temp": 220, "temp_manual": 250, "temp_wait": 120},
            "PETG-CF":  {"temp": 240, "temp_manual": 270, "temp_wait": 140},
            "ABS":      {"temp": 250, "temp_manual": 280, "temp_wait": 150},
            "ASA":      {"temp": 250, "temp_manual": 280, "temp_wait": 150},
            "SILK":     {"temp": 220, "temp_manual": 250, "temp_wait": 120},
            "PET-CF":   {"temp": 270, "temp_manual": 300, "temp_wait": 170},
            "PAHT-CF":  {"temp": 280, "temp_manual": 310, "temp_wait": 180},
            "S-PAHT":   {"temp": 280, "temp_manual": 310, "temp_wait": 180},
            "S-MULTI":  {"temp": 270, "temp_manual": 300, "temp_wait": 170},
            "PA-CF":    {"temp": 270, "temp_manual": 300, "temp_wait": 170},
            "HIPS":     {"temp": 250, "temp_manual": 280, "temp_wait": 150},
            "PVA":      {"temp": 220, "temp_manual": 250, "temp_wait": 120},
            "TPU-90A":  {"temp": 220, "temp_manual": 250, "temp_wait": 120},
            "TPU-95A":  {"temp": 220, "temp_manual": 250, "temp_wait": 120},
            "TPU-64D":  {"temp": 220, "temp_manual": 250, "temp_wait": 120},
            "BVOH":     {"temp": 210, "temp_manual": 240, "temp_wait": 110},
            "ASA-CF":   {"temp": 290, "temp_manual": 320, "temp_wait": 190},
            "ASA-GF":   {"temp": 250, "temp_manual": 280, "temp_wait": 150},
            "ABS-GF":   {"temp": 250, "temp_manual": 280, "temp_wait": 150},
            "PPA-CF":   {"temp": 290, "temp_manual": 320, "temp_wait": 190},
            "PPS-CF":   {"temp": 290, "temp_manual": 320, "temp_wait": 190}
        }

        for option in config.get_prefix_options('filament_'):
            filament_type = option[len('filament_'):].upper()
            try:
                temp = config.getint(option)
                temp_defaults[filament_type] = {
                    "temp": temp,
                    "temp_manual": temp + 30,
                    "temp_wait": temp - 100
                }
            except Exception:
                pass
        self.temp_defaults = temp_defaults
        self.valid_types = list(self.temp_defaults.keys()) + ['?']

        self.gcode = self.printer.lookup_object('gcode')
        self.gcode.register_command('GET_ZCOLOR', self.cmd_GET_ZCOLOR)
        self.gcode.register_command('SET_ZCOLOR', self.cmd_SET_ZCOLOR)
        self.gcode.register_command('PRINT_ZCOLOR', self.cmd_PRINT_ZCOLOR)
        self.gcode.register_command('CHANGE_T_ZCOLOR', self.cmd_CHANGE_T_ZCOLOR)
        self.gcode.register_command('RUN_ZCOLOR', self.cmd_RUN_ZCOLOR)
        self.gcode.register_command('CHANGE_ZCOLOR', self.cmd_CHANGE_ZCOLOR)

        self.gcode.register_command('_T_IN', self.cmd_T_IN)               # Загрузить в голову Tx
        self.gcode.register_command('_T_IN_ZCOLOR', self.cmd_T_IN_ZCOLOR) # Загрузить в голову Tx и выдавать при необходимости
        self.gcode.register_command('_T_OUT', self.cmd_T_OUT)             # Освободить голову
        self.gcode.register_command('_T_STATUS', self.cmd_T_STATUS)       # Получить статус
        self.gcode.register_command('_T_INFO', self.cmd_T_STATUS)         # Получить статус
        self.gcode.register_command('_T_G28', self.cmd_T_G28)             # Защищенный G28
        self.gcode.register_command('_T_RESTORE', self.cmd_T_RESTORE)     # Восстановить сохраненный экструдер
        self.gcode.register_command('_T_PREPARE', self.cmd_T_PREPARE)     # Прогреть и подготовить экструдер
        self.gcode.register_command('_T_SET_GCODE_OFFSET', self.cmd_T_SET_GCODE_OFFSET) # Сохранить Z-Offset
        self.gcode.register_command('_T_RESET_Z_OFFSET', self.cmd_T_RESET_Z_OFFSET) # Сбросить Z-Offset
        self.gcode.register_command('_T_CHANGE_FILAMENT', self.cmd_T_CHANGE_FILAMENT)     # Сменить филамент
        self.gcode.register_command('_T_FIND_ANALOG', self.cmd_T_FIND_ANALOG)   # Поиск аналогичного прутка
        self.gcode.register_command('_T_TEST_PA', self.cmd_TEST_PA)       # Подбор PA
        self.gcode.register_command('_T_PREPARE_RESTORE', self.cmd_T_PREPARE_RESTORE) # Включение всех перенаправлений для восстановления печати после перезагрузки
        self.gcode.register_command('_T_CALIBRATE_EXTRUDERS', self.cmd_T_CALIBRATE_EXTRUDERS)   # Калибровка экструдеров
        self.gcode.register_command('_T_CALIBRATE_DOCK', self.cmd_T_CALIBRATE_DOCK) # Калибровка парковки
        self.gcode.register_command('_T_GOTO_TRASH', self.cmd_T_GOTO_TRASH)   # Перейти в корзину

        self.printer.register_event_handler("klippy:ready", self._handle_ready)

        with open(FFCONFIG + 'general.json', 'r', encoding='utf-8') as file:
            raw = file.read()
            clean = re.sub(r'/\*.*?\*/', '', raw, flags=re.DOTALL)
            data = json.loads(clean)
            self.serialNumber = data['serialNumber']

        with open(FFCONFIG + 'network.json', 'r', encoding='utf-8') as file:
            raw = file.read()
            clean = re.sub(r'/\*.*?\*/', '', raw, flags=re.DOTALL)
            data = json.loads(clean)
            self.checkCode = data['lanModeCode']

        hide_filament_types = config.get('hide_filament_types', '')
        if not hide_filament_types:
            self.hide_filament_types = []
        else:
            self.hide_filament_types = [fil.strip() for fil in hide_filament_types.split(',')]

    def _handle_ready(self):
        self.zmod = self.printer.lookup_object('zmod', None)
        if self.zmod is not None:
            self.lang = self.zmod.get_lang()

        self.get_filament_config('PLA')

        self.COLOR_MAPPING = {}
        try:
            with open(f"/usr/data/config/mod_data/color/{self.lang}.json", 'r', encoding='utf-8') as f:
                self.COLOR_MAPPING = json.load(f)
        except Exception as e:
            self.COLOR_MAPPING = {}

        self.virtual_sd = self.printer.lookup_object('virtual_sdcard')
        self.gcode_move = self.printer.lookup_object('gcode_move', None)
        self.bed_mesh = self.printer.lookup_object('bed_mesh', None)
        self.door_obj = self.printer.lookup_object("gcode_button frontDoor", None)
        self.top_obj = self.printer.lookup_object("gcode_button topDoor", None)
        self.toolhead = self.printer.lookup_object('toolhead')
        self.save_variables = self.printer.lookup_object('save_variables', None)
        self.pa_obj = self.printer.lookup_object('pa_adjust', None)
        self.macro_obj = self.printer.lookup_object('gcode_macro _TEST_POINT', None)

        self.home_buttons = ['extruder_pos1', 'extruder_pos2', 'extruder_pos3', 'extruder_pos4']
        self.grab_buttons = ['extruder_grab1', 'extruder_grab2', 'extruder_grab3', 'extruder_grab4']

        self.home_objs = [self.printer.lookup_object(f"gcode_button {b}", None) for b in self.home_buttons]
        self.grab_objs = [self.printer.lookup_object(f"gcode_button {b}", None) for b in self.grab_buttons]

        # Инициализация датчиков наличия и движения филамента для ex0-ex3
        self.fd_sensors = [self.printer.lookup_object(f"filament_switch_sensor fd_ex{i}", None) for i in range(4)]
        self.fm_sensors = [self.printer.lookup_object(f"filament_motion_sensor fm_ex{i}", None) for i in range(4)]

        if not self.display:
            self._publish_lanes({i + 1: (m, '#' + h) for i, (m, h, _) in enumerate(self._slot_states())})

    def temp_z_offset(self):
        if self.macro_obj is not None:
            variables = getattr(self.macro_obj, 'variables', {})
            try:
                return float(variables.get('temp_z_offset', 0.0))
            except (TypeError, ValueError):
                return 0.0
        return 0.0

    def upgrade_filament_json(self):
        existing_file_data = {}
        try:
            with open(TYPECONFIG, 'r', encoding='utf-8') as f:
                existing_file_data = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            pass

        # Извлекаем или создаем базовый default
        if 'default' in existing_file_data:
            default_filament = existing_file_data['default']
        else:
            default_filament = DEFAULT_FILAMENT_SETTINGS.copy()

        # Заполняем пропущенные поля в default
        for key, val in DEFAULT_FILAMENT_SETTINGS.items():
            if key not in default_filament:
                default_filament[key] = val

        data = {'default': default_filament}

        # Объединяем существующие в файле типы и системные дефолты
        all_filament_types = set(existing_file_data.keys()) | set(self.temp_defaults.keys())

        for filament_name in all_filament_types:
            if filament_name == 'default' or filament_name == '?':
                continue

            # Берем старый профиль из файла, если он был, иначе пустой словарь
            new_filament = existing_file_data.get(filament_name, {}).copy()
            fil_defaults = self.temp_defaults.get(filament_name, default_filament)

            # Проверяем наличие абсолютно всех параметров для профиля
            for key in DEFAULT_FILAMENT_SETTINGS.keys():
                if key not in new_filament:
                    new_filament[key] = fil_defaults.get(key, default_filament[key])
            data[filament_name] = new_filament

        # Вызываем сохранение с флагом полной перезаписи структуры (cleanup=True)
        return self.save_filament_json(data, cleanup=True)

    def save_filament_json(self, data, cleanup=False):
        """Оригинальная очищающая функция сохранения"""
        if cleanup:
            existing_file_data = {}
        else:
            try:
                with open(TYPECONFIG, 'r', encoding='utf-8') as f:
                    existing_file_data = json.load(f)
            except (FileNotFoundError, json.JSONDecodeError):
                existing_file_data = {}

        new_data = {}
        new_data['default'] = data['default'].copy()

        for filament_name in data.keys():
            if filament_name == 'default':
                continue
            new_filament = {}
            if filament_name not in existing_file_data:
                this_filament = data[filament_name]
                for key in this_filament.keys():
                    if key in NO_EXCLUDE_FIELDS or key not in new_data['default'] or this_filament[key] != new_data['default'][key]:
                        new_filament[key] = this_filament[key]
            else:
                this_filament = existing_file_data[filament_name]
                for key in this_filament:
                    new_filament[key] = this_filament[key]
                for key in NO_EXCLUDE_FIELDS:
                    if key not in new_filament:
                        if key in data[filament_name]:
                            new_filament[key] = data[filament_name][key]
            new_data[filament_name] = new_filament

        # Пишем только при изменении
        new_text = json.dumps(new_data, indent=4)
        try:
            with open(TYPECONFIG, 'r', encoding='utf-8') as f:
                old_text = f.read()
        except OSError:
            old_text = None
        if new_text != old_text:
            atomic_write(TYPECONFIG, new_text)
        return new_data

    def get_filament_config(self, filament_type):
        try:
            data = self.upgrade_filament_json()
        except Exception:
            data = {'default': DEFAULT_FILAMENT_SETTINGS.copy()}
        if filament_type not in data and filament_type in self.temp_defaults:
            new_profile = data['default'].copy()
            new_profile.update(self.temp_defaults[filament_type])
            data[filament_type] = new_profile
        config = data.get('default', DEFAULT_FILAMENT_SETTINGS).copy()
        config.update(data.get(filament_type, {}))

        config['filament_type'] = filament_type
        return config

    def get_filament_config_t(self, t):
        # Запрашиваем актуальное состояние ячеек принтера
        if self.display:
            status_code, response_data = self.zsend_post_request("/detail")
        else:
            status_code, response_data = self.get_printer_data_detail()

        # Ищем имя пластика в выбранном слоте
        material_name = 'PLA'
        if status_code:
            slots_info = self.parse_printer_response(response_data)
            for slot in slots_info:
                if int(slot['ID']) == t + 1:
                    material_name = slot['Material']
                    break

        return self.get_filament_config(material_name)

    def set_printer_data_detail(self, slot_id, material_name, hex_color):
        try:
            # До восстановления файла не меняем цвета родного экрана.
            if not self.display and os.path.isfile(FILAMENT_BACKUP):
                raise RuntimeError("Native screen is not stopped yet")
            file_path = FFCONFIG + 'filament.json'
            with open(file_path, 'r', encoding='utf-8') as file:
                raw = file.read()

            match = re.search(r'(/\*.*?\*/)', raw, flags=re.DOTALL)
            if match:
                comment_block = "\n" + match.group(1)
            else:
                comment_block = "\n/* Printer Filament Config                            vector<uint32_t> g_mapFilamentColor = {                            0xFFFFFF,0xFEF043,0xDCF478,0x0ACC38,0x067749,                            0x0C6283,0x0DE2A0,0x75D9F3,0x45A8F9,0x2750E0,                            0x46328E,0xA03CF7,0xF330F9,0xD4B0DC,0xF95D73,                            0xF72224,0x7C4B00,0xF98D33,0xFDEBD5,0xD3C4A3,                            0xAF7836,0x898989,0xBCBCBC,0x161616                        }*/"

            clean = re.sub(r'/\*.*?\*/', '', raw, flags=re.DOTALL)
            filament_cfg = json.loads(clean)

            prefix = f"ex{slot_id - 1}_"

            if material_name in self.valid_types:
                filament_cfg[prefix + "filament_type"] = self.valid_types.index(material_name)
            else:
                filament_cfg[prefix + "filament_type"] = 0

            target_hex = hex_color.replace("#", "").lower()
            available_hex_keys = list(self.COLOR_MAPPING.keys())

            if target_hex in available_hex_keys:
                filament_cfg[prefix + "filament_color"] = available_hex_keys.index(target_hex)
            else:
                filament_cfg[prefix + "filament_color"] = 0

            new_json_str = json.dumps(filament_cfg, indent=3)
            atomic_write(file_path, new_json_str + comment_block)
            if not self.display and 1 <= slot_id <= self.color_limit:
                m, h, _ = self._slot_states()[slot_id - 1]
                self._publish_lanes({slot_id: (m, '#' + h)})

            return 200, {"code": 0, "msg": "OK"}
        except Exception as e:
            return None, {"code": -1, "msg": f"Local save error: {str(e)}"}

    # Изменение слотов (тип, цвет, наличие) -> lane_data для OrcaSlicer, в любом режиме экрана
    def _check_lanes(self, eventtime, slots):
        if eventtime - getattr(self, '_lanes_time', 0.) < 3.:   # не чаще раза в 3 секунды
            return
        self._lanes_time = eventtime
        sv = self.printer.lookup_object('save_variables', None)
        sv = {} if sv is None else sv.allVariables     # катушка Spoolman lane (zmod_afc) - тоже повод обновить
        afc = self.printer.lookup_object('zmod_afc', None)
        lanes = {int(s['ID']): (s['Material'] if s['hasFilament'] else '',
                                (afc and afc.spool_color(int(s['ID']), s['HEX'])) or '#' + (s['HEX'] or 'FFFFFF'),
                                sv.get(f"afc_spool_lane{s['ID']}") or None) for s in slots}
        sent = getattr(self, '_lanes_sent', {})
        next_lanes, self._lanes_next = getattr(self, '_lanes_next', None), lanes   # изменение должно повториться:
        if lanes != sent and lanes == next_lanes:                                # IFS мигает после старта
            self._lanes_sent = lanes
            self._publish_lanes({k: v for k, v in lanes.items() if sent.get(k) != v})

    # Слоты -> Moonraker lane_data для синхронизации OrcaSlicer (без родного экрана)
    def _publish_lanes(self, slots):
        save_variables = getattr(self, 'save_variables', None)
        save_variables = {} if save_variables == None else save_variables.allVariables
        if not self.orca_lanes or save_variables.get('helix', 0) == 1:
            return
        spools = {k: save_variables.get(f'afc_spool_lane{k}') or None for k in slots}

        def worker():
            url = 'http://127.0.0.1:7125/server/database/item'
            for attempt in range(12):
                try:
                    if not getattr(self, '_lane0_removed', False):   # старый формат ключей lane0..
                        requests.delete(url, params={'namespace': 'lane_data', 'key': 'lane0'}, timeout=5)
                        self._lane0_removed = True
                    for zslot, (ztype, zcolor, *_) in slots.items():
                        key = f'lane{zslot}'      # как имена lane AFC и HelixScreen
                        if ztype == '?':   # '' - пустой слот, Orca покажет без филамента
                            requests.delete(url, params={'namespace': 'lane_data', 'key': key}, timeout=5)
                        else:
                            requests.post(url, json={'namespace': 'lane_data', 'key': key, 'value': {
                                'lane': str(zslot - 1), 'material': ztype, 'color': zcolor.upper(), 'name': ztype,
                                'spool_id': spools[zslot]}},
                                timeout=5).raise_for_status()
                    return
                except Exception as e:
                    logging.info(f"zmod_color: lane_data: {e}")
                    time.sleep(5)
        threading.Thread(target=worker, daemon=True).start()

    def _get_active_mesh_profile(self):
        try:
            if self.bed_mesh is not None:
                status = self.bed_mesh.get_status(self.printer.get_reactor().monotonic())
                profile_name = status.get('profile_name', '')
                if profile_name:
                    return profile_name
        except Exception:
            pass
        return None

    def get_printer_ip(self):
        interfaces = ['wlan0']
        for iface in interfaces:
            try:
                result = subprocess.run(
                    ['ip', '-br', 'addr', 'show', iface],
                    capture_output=True, text=True, timeout=5
                )
                if result.returncode == 0:
                    return result.stdout.split()[2].split('/')[0]
            except:
                pass
        return "Not found"

    def get_current_channel(self):
        return self._get_active_extruder(None) + 1

    def zsend_post_request(self, api, payload=None, send_data=None):
        base_ip = self.get_printer_ip()
        url = f"http://{base_ip}:8898{api}"
        headers = {
            "Accept": "*/*",
            "Content-Type": "application/json"
        }
        if send_data is not None:
            data = send_data
        else:
            data = {}

        data["serialNumber"] = self.serialNumber
        data["checkCode"] = self.checkCode

        if payload is not None:
            data["payload"] = payload

        try:
            response = requests.post(
                url,
                json=data,
                headers=headers,
                timeout=60
            )
            try:
                response_json = response.json()
            except ValueError:
                return None, response.text
            if response_json.get("code") == 0:
                return response.status_code, response_json
            else:
                response_json["send_data"] = data
                response_json["send_url"] = url
                return None, response_json
        except requests.exceptions.RequestException as e:
            return None, str(e)

    def get_printer_data_detail(self):
        response_data = {
            "detail": {
                "hasMatlStation": False,
                "indepMatlInfo": {
                    },
                "matlStationInfo": {
                    "slotInfos": []
                }
            }
        }

        response_data["detail"]["hasMatlStation"] = True

        for i, (mat_name, hex_color, has_filament) in enumerate(self._slot_states()):
            slot = {
                "slotId": str(i + 1),
                "materialName": mat_name,
                "materialColor": "#" + hex_color.upper(),
                "hasFilament": has_filament
            }
            response_data["detail"]["matlStationInfo"]["slotInfos"].append(slot)

        if response_data["detail"]["matlStationInfo"]["slotInfos"]:
            first_slot = response_data["detail"]["matlStationInfo"]["slotInfos"][0]
            response_data["detail"]["indepMatlInfo"] = {
                "materialName": first_slot["materialName"],
                "materialColor": first_slot["materialColor"]
            }

        return 200,response_data

    # Кэш filament.json: перечитываем только при изменении mtime, чтобы
    # подписка на статус не парсила файл каждые 0.25с.
    def _read_filament_json_cached(self):
        path = FILAMENT_BACKUP if not self.display and os.path.isfile(FILAMENT_BACKUP) else FFCONFIG + 'filament.json'
        try:
            mtime = os.stat(path).st_mtime
        except OSError:
            return {}
        if getattr(self, '_filament_json_mtime', None) != mtime:
            try:
                with open(path, 'r', encoding='utf-8') as file:
                    raw = file.read()
                    clean = re.sub(r'/\*.*?\*/', '', raw, flags=re.DOTALL)
                    parsed = json.loads(clean)
            except Exception:
                parsed = {}
            if not isinstance(parsed, dict):
                parsed = {}
            self._filament_json = parsed
            self._filament_json_mtime = mtime
        return self._filament_json

    # Единый расчёт слотов для get_printer_data_detail() и get_status():
    # (тип, HEX-ключ без '#', наличие прутка) для каждой головы.
    def _slot_states(self):
        cmd_time = self.printer.get_reactor().monotonic()
        filament_cfg = self._read_filament_json_cached()
        # Динамическое получение упорядоченного списка HEX-ключей из self.COLOR_MAPPING
        available_hex_keys = list(self.COLOR_MAPPING.keys())
        fd_sensors = getattr(self, 'fd_sensors', [])

        states = []
        for i in range(self.color_limit):
            prefix = f"ex{i}_"

            # Определение типа пластика по индексу из self.valid_types
            type_idx = filament_cfg.get(prefix + "filament_type", 0)
            if isinstance(type_idx, int) and 0 <= type_idx < len(self.valid_types):
                mat_name = self.valid_types[type_idx]
            else:
                mat_name = "PLA"

            if mat_name == '?':
                mat_name = 'PLA'

            # Определение HEX-кода цвета по индексу из файла локализации
            color_idx = filament_cfg.get(prefix + "filament_color", 0)
            if isinstance(color_idx, int) and 0 <= color_idx < len(available_hex_keys):
                hex_color = available_hex_keys[color_idx]
            else:
                hex_color = "FFFFFF"

            # Получение статуса из filament_switch_sensor fd_exX
            has_filament = True
            if i < len(fd_sensors) and fd_sensors[i] is not None:
                try:
                    has_filament = bool(fd_sensors[i].get_status(cmd_time).get('filament_detected', False))
                except Exception:
                    pass

            states.append((mat_name, hex_color, has_filament))
        return states

    def _t(self, key, *args):
        # Неизвестный язык (pl, uk, ...) или отсутствующий ключ -> английский
        translations = TRANSLATIONS.get(self.lang) or TRANSLATIONS['en']
        template = translations.get(key) or TRANSLATIONS['en'][key]
        return template.format(*args)

    def parse_printer_response(self, response_data):
        slots_info = []
        slots = response_data.get('detail', {}).get('matlStationInfo', {}).get('slotInfos', [])
        for slot in slots:
            if slot.get('hasFilament', True):
                slot_id = slot.get('slotId', 'N/A')
                material = slot.get('materialName', 'N/A').upper()
                hex_color = slot.get('materialColor', '161616').replace("#", "")
                color_name = self.COLOR_MAPPING.get(hex_color.lower(), hex_color)
                slots_info.append({
                    'ID': slot_id,
                    'Material': material,
                    'Color': color_name,
                    'HEX': hex_color.upper()
                })
        return slots_info

    # Статус для Moonraker (objects/status): слоты в том же формате, что у
    # z_ad5x (ID/Material/Color/HEX/hasFilament), чтобы клиенты использовали
    # один парсер. До klippy:ready COLOR_MAPPING и fd_sensors ещё не
    # созданы, поэтому слотов нет.
    def get_status(self, eventtime):
        status = {
            'active_tool_id': self._live_active_tool_id(),
            'total_tools': self.color_limit,
            'display': self.display,
            'color_limit': self.color_limit,
            'valid_types': list(self.valid_types),
            'hidden_types': list(self.hide_filament_types),
            'slots': [],
            'palette': []
        }
        if not hasattr(self, 'COLOR_MAPPING'):
            return status
        try:
            color_mapping = self.COLOR_MAPPING
            # Палитра в порядке индексов filament.json: цвет вне палитры
            # сохраняется как индекс 0, поэтому клиенту нужен список.
            status['palette'] = [h.upper() for h in color_mapping.keys()]
            for i, (mat_name, hex_color, has_filament) in enumerate(self._slot_states()):
                hex_upper = hex_color.upper()
                status['slots'].append({
                    'ID': str(i + 1),
                    'Material': mat_name.upper(),
                    'Color': color_mapping.get(hex_color.lower(), hex_upper),
                    'HEX': hex_upper,
                    'hasFilament': has_filament
                })
        except Exception:
            status['slots'] = []
            status['palette'] = []
        self._check_lanes(eventtime, status['slots'])
        return status

    # active_tool_id пересчитывается только внутри команд (_T_IN, GET_ZCOLOR...),
    # поэтому после перезагрузки он остаётся -2. Для статуса читаем кнопки
    # напрямую. До klippy:ready кнопок ещё нет, отдаём сохранённое значение.
    def _live_active_tool_id(self):
        if getattr(self, 'home_objs', None) is None:
            return self.active_tool_id
        try:
            return self._get_active_extruder(None)
        except Exception:
            return self.active_tool_id

    def get_extruder_sensor(self):
        return self._get_active_extruder(None) >= 0

    def _get_active_extruder(self, gcmd):
        not_home_indices = []
        on_head_indices = []

        cmd_time = self.printer.get_reactor().monotonic()

        for i in range(4):
            home_obj = self.home_objs[i]

            if home_obj is not None:
                if home_obj.get_status(cmd_time).get('state', '') == "RELEASED":
                    not_home_indices.append(i)

            grab_obj = self.grab_objs[i]
            if grab_obj is not None:
                if grab_obj.get_status(cmd_time).get('state', '') == "PRESSED":
                    on_head_indices.append(i)

        if len(not_home_indices) > 1:
            if gcmd:
                tools_str = ", ".join([f"T{i}" for i in not_home_indices])
                if self.lang == 'ru':
                    msg = f"Больше 1 экструдера не дома! {tools_str}"
                else:
                    msg = f"More than 1 extruder not at home! {tools_str}"
                raise gcmd.error(msg)
            return -2
        if len(on_head_indices) > 1:
            if gcmd:
                tools_str = ", ".join([f"T{i}" for i in on_head_indices])
                if self.lang == 'ru':
                    msg = f"Больше 1 экструдера на голове! {tools_str}"
                else:
                    msg = f"More than 1 extruder on head! {tools_str}"
                raise gcmd.error(msg)
            return -2

        # Все дома, голова пуста
        if len(not_home_indices) == 0 and len(on_head_indices) == 0:
            self.active_tool_id = -1
            if gcmd:
                if self.lang == 'ru':
                    gcmd.respond_raw("// Каретка: -1")
                else:
                    gcmd.respond_raw("// Head: -1")
            return -1

        # Если один не дома, и именно он на голове — возвращаем его номер (0-3)
        if len(not_home_indices) == 1 and len(on_head_indices) == 1:
            if not_home_indices[0] == on_head_indices[0]:
                self.active_tool_id = not_home_indices[0]
                if gcmd:
                    if self.lang == 'ru':
                        gcmd.respond_raw(f"// Каретка: T{not_home_indices[0]}")
                    else:
                        gcmd.respond_raw(f"// Head: T{not_home_indices[0]}")
                return not_home_indices[0]
            else:
                self.active_tool_id = -2
                if gcmd:
                    if self.lang == 'ru':
                        msg = f"Рассинхрон датчиков: T{not_home_indices[0]} не дома, но датчик головы видит T{on_head_indices[0]}!"
                    else:
                        msg = f"Sensor mismatch: T{not_home_indices[0]} is not at home, but head sensor sees T{on_head_indices[0]}!"
                    raise gcmd.error(msg)
                return -2

        self.active_tool_id = -2
        if gcmd:
            tools_str_head = ", ".join([f"T{i}" for i in on_head_indices])
            tools_str_not_home = ", ".join([f"T{i}" for i in not_home_indices])
            if self.lang == 'ru':
                msg = f"Ошибка датчиков: Не дома {tools_str_not_home}. На голове: {tools_str_head}."
            else:
                msg = f"Sensor error: Not at home {tools_str_not_home}. On head: {tools_str_head}."
            raise gcmd.error(msg)
        return -2

    def cmd_T_STATUS(self, gcmd):
        self._get_active_extruder(gcmd)

        query_time = self.printer.get_reactor().monotonic()

        for i in range(4):
            home_obj = self.home_objs[i]
            is_home = (home_obj.get_status(query_time).get('state', '') == "PRESSED") if home_obj else False

            grab_obj = self.grab_objs[i]
            is_head = (grab_obj.get_status(query_time).get('state', '') == "PRESSED") if grab_obj else False

            if is_home and not is_head:
                status = "home"
            elif not is_home and is_head:
                status = "HEAD"
            elif not is_home and not is_head:
                status = "?"
            else:
                status = "ERROR (both)"

            gcmd.respond_raw(f"// T{i}: {status}")

        if self.door_obj is not None:
            door_state = "Close" if self.door_obj.get_status(query_time).get('state', '') == "PRESSED" else "Open"
        else:
            door_state = "UNKNOWN"

        if self.top_obj is not None:
            top_state = "Close" if self.top_obj.get_status(query_time).get('state', '') == "PRESSED" else "Open"
        else:
            top_state = "UNKNOWN"

        gcmd.respond_raw(f"// Door: {door_state}")
        gcmd.respond_raw(f"// Top: {top_state}")
        gcmd.respond_raw(f"// Offset: X={self.gcode_move.homing_position[0]:.3f} Y={self.gcode_move.homing_position[1]:.3f} Z={self.gcode_move.homing_position[2]:.3f} ({self.temp_z_offset():.3f})")

        try:
            with open(FFCONFIG + 'zoffset.json', 'r', encoding='utf-8') as file:
                raw = file.read()
                clean = re.sub(r'/\*.*?\*/', '', raw, flags=re.DOTALL)
                z_cfg = json.loads(clean)
            z_offsets_str = ", ".join([f"T{i}: {float(z_cfg.get(f'z_offset_t{i+1}', 0.0)):.3f}" for i in range(4)])
            gcmd.respond_raw(f"// zoffset.json: {z_offsets_str}")
        except Exception as e:
            gcmd.respond_raw(f"// zoffset.json: Error reading file ({str(e)})")

    def cmd_T_G28(self, gcmd):
        raw_string = gcmd.get('RAW', '').lower()
        params_str = "".join(re.findall(r'[xyz]', raw_string))

        if not params_str:
            params_str = "xyz"

        gcmd.respond_raw(f"// G28 {params_str}")

        active_t = self._get_active_extruder(gcmd)
        if active_t == -1 and 'x' in params_str and 'y' in params_str and 'z' in params_str:
            self.gcode.run_script_from_command("G28.1\nM400")
            return
        else:
            if 'x' in params_str and 'y' in params_str:
                self.gcode.run_script_from_command("G28.1 X Y\nM400")
            else:
                if 'x' in params_str:
                    self.gcode.run_script_from_command("G28.1 X\nM400")
                if 'y' in params_str:
                    self.gcode.run_script_from_command("G28.1 Y\nM400")

        if active_t != -1:
            self.gcode.run_script_from_command("_T_OUT NO_Z=0")

        if 'z' in params_str:
            self.gcode.run_script_from_command("G28.1 Z\nM400")

    def cmd_T_RESTORE(self, gcmd):
        if self.saved_extruder == -1:
            return

        if self.lang == 'ru':
            restore_msg = f"Возврат экструдера T{self.saved_extruder}. Temp {self.saved_temperature:.1f}"
        else:
            restore_msg = f"Restoring extruder T{self.saved_extruder}. Temp {self.saved_temperature:.1f}"
        self.gcode.run_script_from_command(f"RESPOND MSG=\"{restore_msg}\"")

        if self.saved_temperature > 0.0:
            self.gcode.run_script_from_command(f"_WAIT_TEMP T={self.saved_extruder} EXTRUDER_TEMP={self.saved_temperature:.1f} BED_TEMP=0 FROM=_T_RESTORE")

        self.gcode.run_script_from_command(f"_T_IN T={self.saved_extruder}")

        saved_states = getattr(self.gcode_move, 'saved_states', {})
        target_state = saved_states.get('_T_TOOL_STATE', None)

        if target_state is None:
            if self.lang == 'ru':
                msg = "Критическая ошибка: Сохраненное состояние _T_TOOL_STATE не найдено в Klipper!"
            else:
                msg = "Critical error: Saved state _T_TOOL_STATE not found in Klipper!"
            raise gcmd.error(msg)

        move_status = self.gcode_move.get_status(self.printer.get_reactor().monotonic())
        is_absolute = move_status.get('absolute_coordinates', True)
        if not is_absolute:
            self.gcode.run_script_from_command("G90")

        current_z = move_status.get('gcode_position', [0, 0, 0])[2]
        if current_z < 5.0:
            self.gcode.run_script_from_command("G1 Z5.000 F1200\nM400")

        saved_last_position = target_state['last_position']
        saved_base_position = target_state['base_position']

        saved_gcode_x = saved_last_position[0] - saved_base_position[0]
        saved_gcode_y = saved_last_position[1] - saved_base_position[1]
        saved_gcode_z = saved_last_position[2] - saved_base_position[2]

        # Объезжаем экструдеры
        if saved_gcode_x > 250.00:
            self.gcode.run_script_from_command("G1 X250 F6000\nM400")
            self.gcode.run_script_from_command(f"G1 Y{saved_gcode_y:.3f} F6000\nM400")
        self.gcode.run_script_from_command(f"G1 X{saved_gcode_x:.3f} F6000\nM400\nG1 Y{saved_gcode_y:.3f} F6000\nM400\nG1 Z{saved_gcode_z:.3f} F500\nM400")

        # Восстановление физических координат
        self.gcode.run_script_from_command("RESTORE_GCODE_STATE NAME=_T_TOOL_STATE MOVE=1 MOVE_SPEED=100")

        self.saved_extruder = -1
        self.saved_temperature = 0.0


    def cmd_T_RESET_Z_OFFSET(self, gcmd):
        active_t = self._get_active_extruder(gcmd)
        if active_t < 0:
            if self.lang == 'ru':
                raise gcmd.error("Экструдер не установлен в каретку")
            raise gcmd.error("No extruder installed in the carriage")

        try:
            with open(FFCONFIG + 'extruder.json', 'r', encoding='utf-8') as file:
                raw = file.read()
                clean = re.sub(r'/\*.*?\*/', '', raw, flags=re.DOTALL)
                ext_cfg = json.loads(clean)

            tn_z = float(ext_cfg[f"t{active_t}_offset_z"])
            z_station_pos = float(ext_cfg.get("z_station_pos", -1.78))
        except (OSError, ValueError, KeyError) as e:
            if self.lang == 'ru':
                raise gcmd.error(f"Ошибка чтения extruder.json: {str(e)}")
            raise gcmd.error(f"Error reading extruder.json: {str(e)}")

        calc_offset_z = tn_z - z_station_pos + self.plate_z + self.temp_z_offset()

        self.gcode.run_script_from_command(
            f"_SET_GCODE_OFFSET_FAST Z={calc_offset_z:.3f} MOVE=1 MOVE_SPEED=40 FROM=_T_RESET_Z_OFFSET\n"
            f"_T_SET_GCODE_OFFSET Z={calc_offset_z:.3f}"
        )

    # Вставить экструдер в голову
    def cmd_T_IN(self, gcmd):
        t_index = gcmd.get_int('T', None)
        if t_index is None or t_index < 0 or t_index > 3:
            raise gcmd.error("Error: T parameter is required and must be between 0 and 3")
        silent = gcmd.get_int('SILENT', 1)

        homed_axes = self.toolhead.get_status(self.printer.get_reactor().monotonic()).get('homed_axes', '').lower()

        if 'x' not in homed_axes or 'y' not in homed_axes:
            self.gcode.run_script_from_command("G28.1 X Y\nM400")

        try:
            active_t = self._get_active_extruder(gcmd)
        except Exception:
            active_t = -2

        if active_t == t_index and 'z' in homed_axes:
            if self.lang == 'ru':
                gcmd.respond_info(f"T{active_t} уже в голове. Пропуск...")
            else:
                gcmd.respond_info(f"T{active_t} in Head. Skip...")
            return

        if active_t != -1:
            if silent == 0:
                self.active_tool_id = -2
                if self.lang == 'ru':
                    msg = f"Невозможно взять T{t_index}. Каретка занята экструдером T{active_t}! Сначала вызовите _T_OUT."
                else:
                    msg = f"Cannot pick T{t_index}. Carriage is busy with extruder T{active_t}! Call _T_OUT first."
                raise gcmd.error(msg)
            else:
                self.cmd_T_OUT(gcmd)
                try:
                    active_t = self._get_active_extruder(gcmd)
                except Exception:
                    active_t = -2

                if active_t != -1:
                    self.active_tool_id = -2
                    if self.lang == 'ru':
                        msg = f"Невозможно взять T{t_index}. Каретка занята T{active_t}! Сначала вызовите _T_OUT."
                    else:
                        msg = f"Cannot pick T{t_index}. Carriage is busy with T{active_t}! Call _T_OUT first."
                    raise gcmd.error(msg)

        if 'z' not in homed_axes:
            self.gcode.run_script_from_command("G28.1 Z\nM400")

        try:
            with open(FFCONFIG + 'extruder.json', 'r', encoding='utf-8') as file:
                raw = file.read()
                clean = re.sub(r'/\*.*?\*/', '', raw, flags=re.DOTALL)
                ext_cfg = json.loads(clean)
        except Exception as e:
            raise gcmd.error(f"Error reading extruder.json: {str(e)}")

        try:
            with open(FFCONFIG + 'zoffset.json', 'r', encoding='utf-8') as file:
                raw = file.read()
                clean = re.sub(r'/\*.*?\*/', '', raw, flags=re.DOTALL)
                z_cfg = json.loads(clean)
        except Exception as e:
            raise gcmd.error(f"Error reading zoffset.json: {str(e)}")

        # Извлекаем базовые калибровочные значения смещений сопел
        try:
            t0_x = float(ext_cfg["t0_offset_x"])
            t0_y = float(ext_cfg["t0_offset_y"])
            t0_z = float(ext_cfg["t0_offset_z"])

            tn_x = float(ext_cfg[f"t{t_index}_offset_x"])
            tn_y = float(ext_cfg[f"t{t_index}_offset_y"])
            tn_z = float(ext_cfg[f"t{t_index}_offset_z"])

            z_station_pos = float(ext_cfg.get("z_station_pos", -1.78))
        except KeyError as e:
            raise gcmd.error(f"Missing offset variable in extruder.json: {str(e)}")

        # Извлекаем ручной z_offset_tX (z_offset_t1 для T0, z_offset_t2 для T1 и т.д.)
        try:
            manual_z_offset = float(z_cfg[f"z_offset_t{t_index + 1}"])
        except KeyError:
            manual_z_offset = 0.0

        # Вычисляем итоговые смещения G-code (Offsets)
        calc_offset_x = tn_x - t0_x
        calc_offset_y = tn_y - t0_y
        calc_offset_z = tn_z - z_station_pos + manual_z_offset + self.plate_z + self.temp_z_offset()

        # Извлекаем абсолютные координаты парковочного кармана
        # Для T0 ключи без индекса, для остальных — с индексом N
        suffix = "" if t_index == 0 else str(t_index)
        try:
            park_x = float(ext_cfg[f"x_check_pos{suffix}"])
            park_y = float(ext_cfg[f"y_check_pos{suffix}"])
        except KeyError as e:
            raise gcmd.error(f"Missing park position variable in extruder.json: {str(e)}")

        # Вычисляем координату безопасного отхода (X_park - 20)
        park_x_minus_20 = park_x - 20.0

        move_status = self.gcode_move.get_status(self.printer.get_reactor().monotonic())
        is_absolute = move_status.get('absolute_coordinates', True)
        if not is_absolute:
            self.gcode.run_script_from_command("G90")

        current_z = move_status.get('gcode_position', [0, 0, 0])[2]
        if current_z < 5.0:
            self.gcode.run_script_from_command("G1 Z5.000 F1200\nM400")

        success = False
        last_error_msg = ""
        for attempt in range(1, self.retry + 1):
            if self.lang == 'ru':
                gcmd.respond_info(f"Попытка захвата T{t_index}: {attempt} из {self.retry}...")
            else:
                gcmd.respond_info(f"Grab attempt for T{t_index}: {attempt} of {self.retry}...")

            script = [
                f"SET_VELOCITY_LIMIT ACCEL={self.t_accel}",
                "_SET_GCODE_OFFSET_FAST X=0 Y=0 MOVE=1 MOVE_SPEED=100 FROM=_T_IN",
                f"G1 X250 F{self.t_travel_speed * 60}",
                f"G1 Y{park_y:.3f}",
                "G1 X280",
                f"G1 X{park_x:.3f} F{self.t_dock_speed * 60}",
                "M400",
                "MOTOR_GRAB",
                f"G1 X{park_x_minus_20:.3f} F{self.t_undock_speed * 60}",
                "MOTOR_GRAB2",
                f"G1 X250 F{self.t_grab_exit_speed * 60}",
                f"_SET_GCODE_OFFSET_FAST X={calc_offset_x:.3f} Y={calc_offset_y:.3f} MOVE=1 MOVE_SPEED=100 FROM=_T_IN",
                f"_SET_GCODE_OFFSET_FAST Z={calc_offset_z:.3f} MOVE=1 MOVE_SPEED=40 FROM=_T_IN",
                "MOTOR_STOP",
                f"SET_VELOCITY_LIMIT ACCEL={self.t_end_accel}",
                "M400"
            ]
            self.gcode.run_script_from_command("\n".join(script))

            try:
                active_t = self._get_active_extruder(gcmd)
                if active_t == t_index:
                    success = True
                    break
                else:
                    last_error_msg = f"Неверный экструдер в голове (T{active_t} != T{t_index})" if self.lang == 'ru' else f"Wrong extruder in head (T{active_t} != T{t_index})"
            except Exception as e:
                last_error_msg = str(e)

            if self.lang == 'ru':
                gcmd.respond_raw(f"// Предупреждение: Ошибка захвата T{t_index} ({last_error_msg}). Сброс и повтор...")
            else:
                gcmd.respond_raw(f"// Warning: Failed to grab T{t_index} ({last_error_msg}). Retrying...")

            self.gcode.run_script_from_command("\n".join([
                f"SET_VELOCITY_LIMIT ACCEL={self.t_accel}",
                "_SET_GCODE_OFFSET_FAST X=0 Y=0 MOVE=1 MOVE_SPEED=100 FROM=_T_IN",
                f"G1 X250 F{self.t_travel_speed * 60}",
                f"G1 Y{park_y:.3f}",
                f"G1 X{park_x - 10.0:.3f}",
                f"G1 X{park_x:.3f} F{self.t_dock_speed * 60}",
                "MOTOR_RELEASE",
                f"G1 X250 F{self.t_undock_speed * 60}",
                "MOTOR_STOP",
                f"SET_VELOCITY_LIMIT ACCEL={self.t_end_accel}",
                "M400"
            ]))

        if not is_absolute:
            self.gcode.run_script_from_command("G91")

        if not success:
            msg = f"Ошибка T_IN после {self.retry} попыток. Последний сбой: {last_error_msg}" if self.lang == 'ru' else f"T_IN Error after {self.retry} attempts. Last failure: {last_error_msg}"
            raise gcmd.error(msg)


    def _check_dock_seated(self, gcmd, tool):
        # В кармане допустимо одновременное срабатывание двух датчиков T.
        # Остальные экструдеры должны оставаться на своих местах.
        now = self.printer.get_reactor().monotonic()
        seated = False
        for i in range(4):
            home_obj = self.home_objs[i]
            grab_obj = self.grab_objs[i]
            home = home_obj.get_status(now).get('state') if home_obj else None
            grab = grab_obj.get_status(now).get('state') if grab_obj else None
            if i == tool and grab == "PRESSED" and home in ("PRESSED", "RELEASED"):
                seated = home == "PRESSED"
            elif i != tool and home == "PRESSED" and grab == "RELEASED":
                continue
            else:
                msg = f"Ошибка датчиков T{i}: парковка={home}, захват={grab}" if self.lang == 'ru' else f"Tool T{i} sensor error: dock={home}, grab={grab}"
                raise gcmd.error(msg)
        return seated

    # Вернуть экструдер на место
    def cmd_T_OUT(self, gcmd):
        silent = gcmd.get_int('SILENT', 1)
        heater_off = gcmd.get_int('HEATER_OFF', 0)
        no_z = gcmd.get_int('NO_Z', 1)
        save_t = gcmd.get_int('SAVE_T', 0)
        save_t_temp = gcmd.get_int('SAVE_T_TEMP', 0)

        homed_axes = self.toolhead.get_status(self.printer.get_reactor().monotonic()).get('homed_axes', '').lower()

        if 'x' not in homed_axes or 'y' not in homed_axes:
            self.gcode.run_script_from_command("G28.1 X Y\nM400")

        last_error_msg = ""
        try:
            t_index = self._get_active_extruder(gcmd)
        except Exception as e:
            last_error_msg = str(e)
            t_index = -2

        if t_index == -2:
            msg = f"Ошибка датчиков при выгрузке: {last_error_msg}" if self.lang == 'ru' else f"Sensor error during unload: {last_error_msg}"
            raise gcmd.error(msg)

        if t_index == -1:
            if silent == 0:
                if self.lang == 'ru':
                    gcmd.respond_info("Каретка уже пуста, выгрузка не требуется.")
                else:
                    gcmd.respond_info("Carriage is already empty, unload is not required.")
            return

        if heater_off == 1:
            self.gcode.run_script_from_command(f"M104.1 S0 T{t_index}")

        # Логика сохранения состояния
        if save_t == 1:
            self.saved_extruder = t_index
            self.gcode.run_script_from_command("SAVE_GCODE_STATE NAME=_T_TOOL_STATE")

            self.saved_temperature = 0.0
            if save_t_temp == 1:
                extruder_name = "extruder" if t_index == 0 else f"extruder{t_index}"
                extruder_obj = self.printer.lookup_object(extruder_name, None)
                if extruder_obj is not None:
                    current_target = extruder_obj.get_status(self.printer.get_reactor().monotonic()).get('target', 0.0)
                    self.saved_temperature = float(current_target)

                    # Если целевая температура этого конкретного хотенда выше 140, снижаем её
                    slot_config = self.get_filament_config_t(t_index)
                    if self.saved_temperature > slot_config.get('temp_wait'):
                        self.gcode.run_script_from_command(f"M104.1 T{t_index} S{slot_config.get('temp_wait'):.3f}")

        try:
            with open(FFCONFIG + 'extruder.json', 'r', encoding='utf-8') as file:
                raw = file.read()
                clean = re.sub(r'/\*.*?\*/', '', raw, flags=re.DOTALL)
                ext_cfg = json.loads(clean)
        except Exception as e:
            raise gcmd.error(f"Error reading extruder.json: {str(e)}")

        # Извлекаем абсолютные координаты парковочного кармана
        # Для T0 ключи без индекса, для остальных — с индексом N
        suffix = "" if t_index == 0 else str(t_index)
        try:
            park_x = float(ext_cfg[f"x_check_pos{suffix}"])
            park_y = float(ext_cfg[f"y_check_pos{suffix}"])
        except KeyError as e:
            raise gcmd.error(f"Missing park position variable in extruder.json: {str(e)}")

        move_status = self.gcode_move.get_status(self.printer.get_reactor().monotonic())
        is_absolute = move_status.get('absolute_coordinates', True)
        if not is_absolute:
            self.gcode.run_script_from_command("G90")

        active_mesh = None
        if 'z' in homed_axes:
            current_z = move_status.get('gcode_position', [0, 0, 0])[2]
            if current_z < 5.0:
                self.gcode.run_script_from_command("G1 Z5.000 F1200\nM400")
        else:
            active_mesh = self._get_active_mesh_profile()
            if active_mesh:
                self.gcode.run_script_from_command("BED_MESH_CLEAR FROM=_T_OUT")

        # Вычисляем промежуточную точку входа (X_park - 10)
        park_x_minus_10 = park_x - 10.0

        success = False
        recovery_z = None
        last_error_msg = ""
        for attempt in range(1, self.retry + 1):
            if self.lang == 'ru':
                gcmd.respond_info(f"Попытка разгрузки T{t_index}: {attempt} из {self.retry}...")
            else:
                gcmd.respond_info(f"Unload attempt for T{t_index}: {attempt} of {self.retry}...")

            script = [
                f"SET_VELOCITY_LIMIT ACCEL={self.t_accel}",
                "_SET_GCODE_OFFSET_FAST X=0 Y=0 MOVE=1 MOVE_SPEED=100 FROM=_T_OUT",
                f"G1 X250 F{self.t_travel_speed * 60}",
                f"G1 Y{park_y:.3f}",
                f"G1 X{park_x_minus_10:.3f}",
                f"G1 X{park_x:.3f} F{self.t_dock_speed * 60}",
                "M400"
            ]
            try:
                self.gcode.run_script_from_command("\n".join(script))
                seated = self._check_dock_seated(gcmd, t_index)
                if not seated:
                    reactor = self.printer.get_reactor()
                    reactor.pause(reactor.monotonic() + 0.1)
                    seated = self._check_dock_seated(gcmd, t_index)
                if seated:
                    self.gcode.run_script_from_command("\n".join([
                        "MOTOR_RELEASE",
                        f"G1 X250 F{self.t_undock_speed * 60}",
                        "MOTOR_STOP",
                        f"SET_VELOCITY_LIMIT ACCEL={self.t_end_accel}",
                        "M400"
                    ]))
                    active_t = self._get_active_extruder(gcmd)
                    success = active_t == -1
                    if not success:
                        last_error_msg = f"Ошибка датчиков после освобождения T{t_index}" if self.lang == 'ru' else f"Sensor error after releasing T{t_index}"
                    # После открытия защёлки нельзя повторять парковку вслепую.
                    break

                last_error_msg = f"T{t_index} не установлен в держатель" if self.lang == 'ru' else f"T{t_index} is not seated in its dock"
                if attempt == self.retry:
                    break
                # Отходим от держателя с закрытой защёлкой.
                self.gcode.run_script_from_command(
                    f"G1 X250 F{self.t_undock_speed * 60}\nM400")
                if self._check_dock_seated(gcmd, t_index):
                    raise gcmd.error(last_error_msg)

                # При возможном пропуске шагов базируем XY только один раз.
                if recovery_z is None:
                    status = self.toolhead.get_status(self.printer.get_reactor().monotonic())
                    z = self.toolhead.get_position()[2]
                    if 'z' not in status.get('homed_axes', '') or z + 2.0 > status['axis_maximum'][2]:
                        msg = "Невозможно безопасно базировать XY: нет запаса по Z" if self.lang == 'ru' else "Cannot safely rehome XY: Z is not homed or has no clearance"
                        raise gcmd.error(msg)
                    msg = f"T{t_index} не припаркован: повторное базирование XY" if self.lang == 'ru' else f"T{t_index} not seated: rehoming XY"
                    gcmd.respond_info(msg)
                    recovery_z = z
                    self.toolhead.manual_move([None, None, z + 2.0], 20.0)
                    self.toolhead.wait_moves()
                    self.gcode.run_script_from_command("G28.1 X Y\nM400")
                    if self._check_dock_seated(gcmd, t_index):
                        raise gcmd.error(last_error_msg)
            except Exception as e:
                last_error_msg = str(e)
                break

        if not success:
            self.active_tool_id = -2
            if not self.printer.is_shutdown():
                try:
                    self.gcode.run_script_from_command(f"SET_VELOCITY_LIMIT ACCEL={self.t_end_accel}")
                finally:
                    if not is_absolute and not self.printer.is_shutdown():
                        self.gcode.run_script_from_command("G91")
            msg = f"Ошибка T_OUT: {last_error_msg}" if self.lang == 'ru' else f"T_OUT error: {last_error_msg}"
            raise gcmd.error(msg)

        if not is_absolute:
            self.gcode.run_script_from_command("G91")

        if recovery_z is not None:
            self.toolhead.manual_move([None, None, recovery_z], 20.0)
            self.toolhead.wait_moves()

        if 'z' in homed_axes:
            if no_z != 1:
                self.gcode.run_script_from_command("_SET_GCODE_OFFSET_FAST Z=0 MOVE=1 MOVE_SPEED=100 FROM=_T_OUT\nM400")
        else:
            if active_mesh:
                self.gcode.run_script_from_command(f"BED_MESH_PROFILE LOAD={active_mesh} FROM=_T_OUT")

        # Восстановление физических координат
        if save_t == 1:
            self.gcode.run_script_from_command("RESTORE_GCODE_STATE NAME=_T_TOOL_STATE MOVE=1 MOVE_SPEED=100")

        self.active_tool_id = -1

    def cmd_GET_ZCOLOR(self, gcmd):
        silent = gcmd.get_int('SILENT', 0)

        if silent == 0:
            gcmd.respond_raw("// action:prompt_end")
        if self.display:
            status_code, response_data = self.zsend_post_request("/detail")
        else:
            status_code, response_data = self.get_printer_data_detail()
        if status_code:
            if silent == 0:
                #gcmd.respond_raw(json.dumps(response_data))
                gcmd.respond_raw(f"// action:prompt_begin {self._t('prompt_material')}")

            result = self.parse_printer_response(response_data)

            prompt_text = f"Extruder: None ({self.get_current_channel()})"
            button_text = ""
            if self.get_extruder_sensor():
                prompt_text = f"Extruder: {self.get_current_channel()}"
                if not self.display:
                    for slot in result:
                        if self.get_current_channel() == int(slot['ID']):
                            prompt_text = f"Extruder: {self.get_current_channel()}: {slot['Material']}/{slot['Color']}"
                            if silent == 0:
                                button_text = f"// action:prompt_button {self._t('remove_from_extruder')}|_T_OUT_ZCOLOR|{slot['HEX']}"
                            break
                else:
                    button_text = f"// action:prompt_button {self._t('remove_from_extruder')}|_T_OUT_ZCOLOR|primary"

            if silent == 0:
                gcmd.respond_raw(f"// action:prompt_text {prompt_text}")
                if button_text:
                    gcmd.respond_raw(f"{button_text}")
                gcmd.respond_raw(f"// action:prompt_text {self._t('prompt_choose')}")
                gcmd.respond_raw("// action:prompt_button_group_start")
            else:
                gcmd.respond_raw(f"// {prompt_text}")
            for slot in result:
                color_name = slot['Color'].replace('_', '/', 1) if slot['Color'].startswith('_') else ''
                btn_text = f"{slot['ID']}: {slot['Material']}{color_name}"
                if silent == 0:
                    gcmd.respond_raw(f"// action:prompt_button {btn_text}|RUN_ZCOLOR SLOT={slot['ID']} HEX={slot['HEX']} TYPE={slot['Material']}|{slot['HEX']}")
                else:
                    gcmd.respond_raw(f"// {btn_text}/{slot['HEX']}")

            if silent == 0:
                gcmd.respond_raw("// action:prompt_button_group_end")
                gcmd.respond_raw(f"// action:prompt_footer_button {self._t('reset_colors')}|RESET_ZCOLOR")
                gcmd.respond_raw("// action:prompt_footer_button Ok|RESPOND TYPE=command MSG=action:prompt_end")
                gcmd.respond_raw("// action:prompt_show")
        else:
            gcmd.respond_raw(self._t('no_response', json.dumps(response_data)))

    def get_allowed_tool_count(self, gcmd):
        return self.color_limit

    def rgb_to_lab(self, r, g, b):
        """sRGB (0-255) → CIE LAB (D65)"""
        r, g, b = r / 255.0, g / 255.0, b / 255.0
        # sRGB to linear
        r = ((r + 0.055) / 1.055) ** 2.4 if r > 0.04045 else r / 12.92
        g = ((g + 0.055) / 1.055) ** 2.4 if g > 0.04045 else g / 12.92
        b = ((b + 0.055) / 1.055) ** 2.4 if b > 0.04045 else b / 12.92
        # Linear RGB → XYZ (D65)
        x = r * 0.4124564 + g * 0.3575761 + b * 0.1804375
        y = r * 0.2126729 + g * 0.7151522 + b * 0.0721750
        z = r * 0.0193339 + g * 0.1191920 + b * 0.9503041
        # Normalize to D65 white point
        x, y, z = x / 0.95047, y / 1.00000, z / 1.08883
        # XYZ → LAB
        def f(t): return t ** (1/3) if t > 0.008856 else (7.787 * t) + 16/116
        l = 116 * f(y) - 16
        a = 500 * (f(x) - f(y))
        b = 200 * (f(y) - f(z))
        return l, a, b

    def delta_e76(self, l1, a1, b1, l2, a2, b2):
        """Перцептуальное расстояние ΔE76"""
        return ((l1 - l2) ** 2 + (a1 - a2) ** 2 + (b1 - b2) ** 2) ** 0.5

    def get_used_colors(self, gcmd, plate=1):
        # Return (Success_bool, list_of_tuples, plates)
        # list_of_tuples: (tool ID, color, material)
        # plates: нарезанные платы 3mf ([1] для обычного gcode)
        save_variables = {} if self.save_variables == None else self.save_variables.allVariables
        scan_files_setting = save_variables.get('scan_file_colors', 0)

        fname = gcmd.get('FILENAME', '')
        plates = [1]

        auto_assign = gcmd.get_int('AUTO_ASSIGN', 0)
        if auto_assign == 1:
            scan_files_setting = 1

        if fname.lower().endswith('.3mf'):
            plates = self.zmod.get_plates(fname) or [plate]
            sorted_colors = self.zmod.get_colors(fname, plate, gcmd)

            if sorted_colors:
                return (True, sorted_colors, plates)

            scan_files_setting = 0

        if scan_files_setting == 0:
            tool_count = self.get_allowed_tool_count(gcmd)
            return (False, [(i, '', '') for i in range(tool_count)], plates)

        if fname == '':
            raise gcmd.error(self._t('error_no_filename'))

        result_colors = []
        highest_result_color = -1
        filament_color_line = ''
        filament_type_line = ''

        color_data_line = ''
        found_data = False

        try:
            f = open(f"/usr/data/gcodes/{fname}", 'r', encoding='utf-8', errors='ignore')
        except OSError as e:
            raise gcmd.error(f"Cannot read G-code file '{fname}': {e}")
        with f:
            lines = 0
            self.zmod._throttle_reset()
            for line_raw in f:
                lines += 1
                if lines % THROTTLE_LINES == 0:
                    self.zmod._throttle()

                if line_raw[:1] in SKIP_LINE_FIRST_CHARS:
                    continue

                line = line_raw.strip().casefold()
                if len(line) == 0:
                    continue
                if line[0] == 't':
                    main_part = line.split(';', 1)[0].split(' ', 1)[0].strip()
                    try:
                        index = int(main_part[1:])
                        if index not in result_colors:
                            result_colors += [index]
                        highest_result_color = max(highest_result_color, index)
                        found_data = True
                    except:
                        pass
                elif line[0] == ';':
                    if line.startswith('; filament_colour ='):
                        _, _, filament_color_line = line.partition('=')
                        found_data = True
                    if line.startswith('; filament_type ='):
                        _, _, filament_type_line = line.partition('=')
                        found_data = True
                    if line.startswith('; zmod_color_data ='):
                        _, _, color_data_line = line.partition('=')
                        found_data = True
                        break
                    if line.startswith('; header_block_end'):
                        if scan_files_setting == 2:
                            tool_count = self.get_allowed_tool_count(gcmd)
                            return (found_data, [(i, '', '') for i in range(tool_count)], plates)
                        else:
                            gcmd.respond_raw(f"// {self._t('no_prepared_data_scanning')}")

        self.zmod._throttle_done("scan colors")

        if color_data_line == '':
            filament_colors = filament_color_line.strip().split(';')
            filament_types = filament_type_line.strip().split(';')

            if filament_colors[0] == '':
                filament_colors = []
            if filament_types[0] == '':
                filament_types = []

            if len(result_colors) == 0:
                result_colors = [0]
                highest_result_color = 0

            if len(filament_colors) <= highest_result_color:
                filament_colors += [''] * (highest_result_color + 1 - len(filament_colors))

            if len(filament_types) <= highest_result_color:
                filament_types += [''] * (highest_result_color + 1 - len(filament_types))
        else:
            color_data_params = color_data_line.strip().split('|')
            result_colors = [int(color_index) for color_index in color_data_params[0].split(',')]
            filament_colors = color_data_params[1].split(',')
            filament_types = color_data_params[2].split(',')

        sorted_colors = sorted([(tool_index, filament_colors[tool_index], filament_types[tool_index]) for tool_index in result_colors])

        found_data = True
        if len(result_colors) == 1 and result_colors[0] == 0 and filament_colors[0] == '' and filament_types[0] == '':
            found_data = False

        return (found_data, sorted_colors, plates)

    @staticmethod
    def _parse_hex_color(value):
        """'#RRGGBB', 'RRGGBB', '#RRGGBBAA', '#RGB' -> (r, g, b) или None."""
        if not isinstance(value, str):
            return None
        v = value.strip().strip('"\'').lstrip('#')
        if len(v) in (3, 4):
            v = ''.join(c * 2 for c in v[:3])
        elif len(v) in (6, 8):
            v = v[:6]
        else:
            return None
        try:
            return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)
        except ValueError:
            return None

    def get_auto_tool_assignments(self, gcmd, orig_tools, raw_slots, output_text, one_based_indexes):
        if len(raw_slots) == 0:
            return AUTO_ASSIGN_MATERIAL_FAILURE | AUTO_ASSIGN_COLOR_FAILURE

        result_flags = 0

        slots = [slot.copy() for slot in raw_slots]
        for slot in slots:
            try:
                slot['red'] = int(slot['HEX'][0:2], 16)
                slot['green'] = int(slot['HEX'][2:4], 16)
                slot['blue'] = int(slot['HEX'][4:6], 16)
            except:
                slot['red'] = -1
                slot['green'] = -1
                slot['blue'] = -1

        tools = [0] * len(orig_tools)
        file_colors = self.file_colors

        for iTool in range(len(tools)):
            for file_color in file_colors:
                if iTool == file_color[0]:  # not a failure if we don't find any match between i and file_color[0] - it is expected on unused tool indexes
                    if self.lang == 'ru':
                        tool_name = f"T{iTool}" if not one_based_indexes else f"цвет {iTool + 1}"
                    else:
                        tool_name = f"tool T{iTool}" if not one_based_indexes else f"color {iTool + 1}"
                    candidates = []
                    if file_color[2] != '':
                        for slot in slots:
                            if (slot['Material'].casefold() == file_color[2].casefold()):
                                candidates += [slot]
                    if len(candidates) == 0:
                        result_flags |= AUTO_ASSIGN_MATERIAL_FAILURE
                        this_material_failure = True
                        candidates = slots
                        output_text += [f"// {self._t('auto_assign_no_material_match', tool_name)}"]
                    else:
                        result_flags |= AUTO_ASSIGN_ANY_SUCCESS
                        this_material_failure = False

                    file_rgb = self._parse_hex_color(file_color[1])
                    if file_rgb is None:
                        result_flags |= AUTO_ASSIGN_COLOR_FAILURE
                        if not this_material_failure:
                            tools[iTool] = int(candidates[0]['ID'])
                        output_text += [f"// {self._t('auto_assign_no_color_match', tool_name)}"]
                        continue

                    closest_slot = None
                    closest_slot_difference = float('inf')

                    # Преобразуем цвет файла в LAB один раз
                    fc_r, fc_g, fc_b = file_rgb
                    fl, fa, fb = self.rgb_to_lab(fc_r, fc_g, fc_b)

                    for slot in candidates:
                        if slot['red'] < 0 or slot['green'] < 0 or slot['blue'] < 0:
                            continue
                        sl, sa, sb = self.rgb_to_lab(slot['red'], slot['green'], slot['blue'])
                        this_color_difference = self.delta_e76(fl, fa, fb, sl, sa, sb)

                        if this_color_difference < closest_slot_difference:
                            closest_slot = slot
                            closest_slot_difference = this_color_difference

                    if closest_slot == None:
                        result_flags |= AUTO_ASSIGN_COLOR_FAILURE
                        if not this_material_failure:
                            tools[iTool] = int(candidates[0]['ID'])
                        output_text += [f"// {self._t('auto_assign_no_color_match', tool_name)}"]
                        continue

                    result_flags |= AUTO_ASSIGN_ANY_SUCCESS

                    if closest_slot_difference >= AUTO_ASSIGN_WEAK_COLOR_CUTOFF:
                        result_flags |= AUTO_ASSIGN_COLOR_WEAK

                    if closest_slot_difference >= AUTO_ASSIGN_WEAK_COLOR_CUTOFF:
                        output_text += [f"// {self._t('auto_assign_weak_match', tool_name, closest_slot['ID'])}"]
                    else:
                        output_text += [f"// {self._t('auto_assign_success', tool_name, closest_slot['ID'])}"]

                    tools[iTool] = int(closest_slot['ID'])

        if (result_flags & AUTO_ASSIGN_ANY_SUCCESS) != 0:  # Safety check - only write back to orig_tools if success flag has been marked
            for i in range(len(tools)):
                if tools[i] > 0:
                    orig_tools[i] = tools[i]
                    if (result_flags & AUTO_ASSIGN_DUPLICATE) == 0:
                        for iDupCheck in range(i):
                            if tools[iDupCheck] > 0 and tools[iDupCheck] == tools[i]:
                                result_flags |= AUTO_ASSIGN_DUPLICATE
                                break
        return result_flags

    def cmd_SET_ZCOLOR(self, gcmd):
        save_variables = {} if self.save_variables == None else self.save_variables.allVariables
        one_based_indexes = (save_variables.get('color_menu_1_based', 0) != 0)

        silent = gcmd.get_int('SILENT', 0)

        fname = gcmd.get('FILENAME', '')
        if fname == '':
            raise gcmd.error(self._t('error_no_filename'))

        leveling = gcmd.get_int('LEVELING', 0)
        if leveling not in (0, 1):
            raise gcmd.error(self._t('error_leveling', leveling))

        autopa = gcmd.get_int('AUTOPA', 0)
        if autopa not in (0, 1):
            raise gcmd.error(self._t('error_autopa', autopa))

        plate = self.zmod.get_plate(gcmd, fname)

        auto_assign_setting = 0
        tools_given = sorted(int(k[1:]) for k in gcmd.get_command_parameters() if k[:1] == 'T' and k[1:].isdigit())
        if gcmd.get_int('ALLOWED_TOOL_COUNT', 0) == 0 and tools_given and gcmd.get_int('AUTO_ASSIGN', 0) == 0:   # сопоставление передано - файл не сканируем
            self.file_colors = [(t, '', '') for t in tools_given]
            self.file_colors_key = self._file_colors_key(fname, plate)
        elif gcmd.get_int('ALLOWED_TOOL_COUNT', 0) == 0:
            colors_found, self.file_colors, self.file_plates = self.get_used_colors(gcmd, plate)
            self.file_colors_key = self._file_colors_key(fname, plate)
            if colors_found:
                auto_assign_setting = save_variables.get('auto_assign_colors', 0)

        auto_assign = gcmd.get_int('AUTO_ASSIGN', auto_assign_setting)

        file_colors = self.file_colors
        color_indexes = [file_color[0] for file_color in file_colors]

        leveling_text = (
            self._t('prompt_leveling_on')
            if leveling
            else self._t('prompt_leveling_off')
        )

        autopa_text = (
            "Auto PA"
            if autopa
            else "Not Auto PA"
        )

        auto_selection_output_text = []

        if self.display:
            status_code, response_data = self.zsend_post_request("/detail")
        else:
            status_code, response_data = self.get_printer_data_detail()
        if status_code:
            allowed_tool_count = (max(file_colors, key=lambda entry: entry[0])[0] + 1) if file_colors else gcmd.get_int('ALLOWED_TOOL_COUNT', max([int(k[1:]) + 1 for k in gcmd.get_command_parameters() if k[:1] == 'T' and k[1:].isdigit()] or [1]))

            result = self.parse_printer_response(response_data)

            if auto_assign == 0:
                default_values = [result[i]['ID'] if i < len(result) else result[-1]['ID'] for i in range(allowed_tool_count)] if result else [1] * allowed_tool_count
                tools = []
                for i in range(allowed_tool_count):
                    tools += [gcmd.get_int(f"T{i}", int(default_values[i]))]
            else:
                tools = [1] * allowed_tool_count
                auto_result = self.get_auto_tool_assignments(gcmd, tools, result, auto_selection_output_text, one_based_indexes)
                if silent == 2 and ((auto_assign & ~AUTO_ASSIGN_ANY_SUCCESS) & (auto_result & ~AUTO_ASSIGN_ANY_SUCCESS)) != 0:
                    silent = 0

            for i, tool in enumerate(tools):
                if tool < 1 or tool > self.color_limit:
                    raise gcmd.error(self._t('error_tool', i, tool))

            if silent == 0:
                current_tools_param_text = ""
                for i in range(allowed_tool_count):
                    current_tools_param_text += f" T{i}={tools[i]}"
                current_tools_param_text = current_tools_param_text[1:]

                gcmd.respond_raw("// action:prompt_end")
                gcmd.respond_raw(f"// action:prompt_begin {self._t('prompt_material')}")
                prompt_text = f"Extruder: None ({self.get_current_channel()})"
                if self.get_extruder_sensor():
                    prompt_text = f"Extruder: {self.get_current_channel()}"
                    for slot in result:
                        if self.get_current_channel() == int(slot['ID']):
                            prompt_text = f"Extruder: {self.get_current_channel()}: {slot['Material']}/{slot['Color']}"
                            break

                gcmd.respond_raw(f"// action:prompt_text {fname}[{plate}]|{prompt_text}")

                # Кнопка платы (только если нарезано больше одной): листает нарезанные платы по кругу
                if len(self.file_plates) > 1:
                    cur_pos = self.file_plates.index(plate) if plate in self.file_plates else 0
                    next_plate = self.file_plates[(cur_pos + 1) % len(self.file_plates)]
                    plate_text = self._t('plate', plate, self.file_plates[-1])
                    gcmd.respond_raw("// action:prompt_button_group_start")
                    # ALLOWED_TOOL_COUNT=0 -> пересканировать цвета новой платы, T-привязки сбрасываются
                    gcmd.respond_raw(
                        f"// action:prompt_button {plate_text}|"
                        f"SET_ZCOLOR SILENT={silent} FILENAME=\"{fname}\" PLATE={next_plate} "
                        f"AUTOPA={autopa} LEVELING={leveling} ALLOWED_TOOL_COUNT=0|primary"
                    )
                    gcmd.respond_raw("// action:prompt_button_group_end")

                gcmd.respond_raw("// action:prompt_button_group_start")
                color = "006400" if leveling == 1 else "808080"
                gcmd.respond_raw(f"// action:prompt_button {leveling_text}|SET_ZCOLOR SILENT={silent} FILENAME=\"{fname}\" PLATE={plate} AUTOPA={int(autopa)} LEVELING={int(not leveling)} ALLOWED_TOOL_COUNT={allowed_tool_count} {current_tools_param_text}|{color}")
                color = "006400" if autopa == 1 else "808080"
                gcmd.respond_raw(f"// action:prompt_button {autopa_text}|SET_ZCOLOR SILENT={silent} FILENAME=\"{fname}\" PLATE={plate} AUTOPA={int(not autopa)} LEVELING={int(leveling)} ALLOWED_TOOL_COUNT={allowed_tool_count} {current_tools_param_text}|{color}")
                color = "202020" if auto_assign == 0 else \
                        "EE0000" if (auto_result & AUTO_ASSIGN_ANY_SUCCESS) == 0 or (auto_result & (AUTO_ASSIGN_MATERIAL_FAILURE | AUTO_ASSIGN_COLOR_FAILURE)) != 0 else \
                        "AAAA00" if (auto_result & (AUTO_ASSIGN_COLOR_WEAK | AUTO_ASSIGN_DUPLICATE)) != 0 else \
                        "00DD00"
                gcmd.respond_raw(f"// action:prompt_button {self._t('auto_select_colors')}|SET_ZCOLOR SILENT={silent} AUTO_ASSIGN=1 FILENAME=\"{fname}\" PLATE={plate} AUTOPA={autopa} LEVELING={leveling} ALLOWED_TOOL_COUNT=0 {current_tools_param_text}|{color}")
                gcmd.respond_raw("// action:prompt_button_group_end")

                # gcmd.respond_raw(f"// action:prompt_text {self._t('prompt_map_color')}")

                buttons_per_group = 4
                if len(color_indexes) < 10:
                    buttons_per_group = 3
                if len(color_indexes) < 7:
                    buttons_per_group = 2
                if len(color_indexes) < 5:
                    buttons_per_group = 1

                button_index = 0

                for tool_idx, tool_val in enumerate(tools):
                    if tool_idx not in color_indexes:
                        continue
                    if button_index % buttons_per_group == 0:
                        gcmd.respond_raw("// action:prompt_button_group_start")

                    # 1. Извлекаем данные о цвете и типе из self.file_colors для текущего tool_idx
                    file_match = next((fc for fc in self.file_colors if fc[0] == tool_idx), None)
                    file_color_hex = ""
                    file_material = ""

                    if file_match:
                        raw_file_color = file_match[1].strip().replace("#", "").upper() if file_match[1] else ""
                        if raw_file_color and len(raw_file_color) == 6:
                            file_color_hex = raw_file_color
                        file_material = file_match[2].strip().upper() if file_match[2] else ""

                    # 2. Формируем текст и параметры цвета в зависимости от наличия данных из файла
                    if file_color_hex:
                        raw_color_name  = self.COLOR_MAPPING.get(file_color_hex.lower(), file_color_hex)
                        file_color_name = raw_color_name.replace('_', '/', 1) if raw_color_name.startswith('_') else ''
                        file_btn_color_param = f"|{file_color_hex}"
                    else:
                        file_color_name = '/?'
                        file_btn_color_param = "|primary"

                    if file_material:
                        file_mat_display = file_material
                    else:
                        file_mat_display = '?'

                    file_btn_text = f"{file_mat_display}{file_color_name}"

                    for slot_info in result:
                        if int(slot_info['ID']) != tool_val:
                            continue
                        color_name = slot_info['Color'].replace('_', '/', 1) if slot_info['Color'].startswith('_') else ''
                        tool_name = f"T{tool_idx}" if not one_based_indexes else str(tool_idx+1)

                        params = f"LEVELING={leveling} AUTOPA={autopa} FILENAME=\"{fname}\" PLATE={plate} ALLOWED_TOOL_COUNT={allowed_tool_count} {current_tools_param_text}"

                        gcmd.respond_raw(
                            f"// action:prompt_button {tool_name}: {file_btn_text} ->|"
                            f"CHANGE_T_ZCOLOR T={tool_idx} {params}{file_btn_color_param}"
                        )

                        btn_text = (
                            f"{slot_info['ID']}: "
                            f"{slot_info['Material']}{color_name}"
                        )
                        gcmd.respond_raw(
                            f"// action:prompt_button {btn_text}|"
                            f"CHANGE_T_ZCOLOR T={tool_idx} {params}|{slot_info['HEX']}"
                        )
                    if button_index % buttons_per_group == (buttons_per_group - 1) or tool_idx == allowed_tool_count - 1:
                        gcmd.respond_raw("// action:prompt_button_group_end")
                    button_index += 1

                gcmd.respond_raw(f"// action:prompt_footer_button {self._t('cancel')}|RESPOND TYPE=command MSG=action:prompt_end")
                gcmd.respond_raw(
                    f"// action:prompt_footer_button {self._t('send_print')}|"
                    f"PRINT_ZCOLOR LEVELING={leveling} AUTOPA={autopa} FILENAME=\"{fname}\" PLATE={plate} ALLOWED_TOOL_COUNT={allowed_tool_count} "
                    f"{current_tools_param_text}|red"
                )
                gcmd.respond_raw("// action:prompt_show")

                for line in auto_selection_output_text:
                    gcmd.respond_raw(line)
            else:
                gcmd.respond_raw(f"// {fname}")
                gcmd.respond_raw(f"// {leveling_text}")
                gcmd.respond_raw(f"// {autopa_text}")
                gcmd.respond_raw("// SAVE_ZMOD_DATA SILENT=1")
                gcmd.respond_raw(self._t('hide_color_selection'))

                if auto_assign > 1:
                    # Success bit flag is ignored
                    # The rest is AND'd with the auto assign result, if this is non-zero, print is aborted
                    pass_check = ((auto_assign & ~AUTO_ASSIGN_ANY_SUCCESS) & (auto_result & ~AUTO_ASSIGN_ANY_SUCCESS))
                    if pass_check != 0:
                        for line in auto_selection_output_text:
                            gcmd.respond_raw(line)
                        raise gcmd.error(self._t('error_auto_assign_result', pass_check))

                for tool_idx, tool_val in enumerate(tools):
                    for slot_info in result:
                        if int(slot_info['ID']) != tool_val:
                            continue
                        if tool_idx not in [file_color[0] for file_color in self.file_colors]:
                            continue
                        gcmd.respond_raw(
                            f"T{tool_idx} -> "
                            f"{slot_info['ID']}: "
                            f"{slot_info['Material']}/{slot_info['Color']}"
                        )

                new_gcmd_params = {
                        'LEVELING': leveling, 'AUTOPA': autopa, 'FILENAME': fname, 'PLATE': plate, 'ALLOWED_TOOL_COUNT': allowed_tool_count
                        }

                for i in range(len(tools)):
                    new_gcmd_params[f"T{i}"] = tools[i]

                gcmd2 = self.gcode.create_gcode_command("PRINT_ZCOLOR", "PRINT_ZCOLOR", new_gcmd_params)
                self.cmd_PRINT_ZCOLOR(gcmd2)
        else:
            gcmd.respond_raw(self._t('no_response', json.dumps(response_data)))

    def cmd_PRINT_ZCOLOR(self, gcmd):
        gcmd.respond_raw("// action:prompt_end")
        fname = gcmd.get('FILENAME', '')
        if fname == '':
            raise gcmd.error(self._t('error_no_filename'))

        leveling = gcmd.get_int('LEVELING', 0)
        if leveling not in (0, 1):
            raise gcmd.error(self._t('error_leveling', leveling))

        autopa = gcmd.get_int('AUTOPA', 0)
        if autopa not in (0, 1):
            raise gcmd.error(self._t('error_autopa', autopa))

        if self.display:
            status_code, response_data = self.zsend_post_request("/detail")
        else:
            status_code, response_data = self.get_printer_data_detail()
        if status_code:
            allowed_tool_count = gcmd.get_int('ALLOWED_TOOL_COUNT', self.get_allowed_tool_count(gcmd))
            result = self.parse_printer_response(response_data)

            default_values = [result[i]['ID'] if i < len(result) else result[-1]['ID'] for i in range(allowed_tool_count)] if result else [1] * allowed_tool_count

            tools = []
            for i in range(allowed_tool_count):
              tools += [gcmd.get_int(f"T{i}", int(default_values[i]))]

            # Индексы TN, реально используемые в файле, берём из последнего SET_ZCOLOR,
            used_idx = list(range(len(tools)))
            if self.file_colors and self.file_colors_key == self._file_colors_key(fname, gcmd.get_int('PLATE', 1)):
                known = sorted(set(fc[0] for fc in self.file_colors if 0 <= fc[0] < len(tools)))
                if known:
                    used_idx = known

            for i, tool in enumerate(tools):
                if tool < 1 or tool > self.color_limit:
                    raise gcmd.error(self._t('error_tool', i, tool))

            material_mappings = []

            for tool_idx, tool_val in enumerate(tools):
                for slot_info in result:
                    if int(slot_info['ID']) != tool_val:
                        continue
                    material_mappings.append({
                        "toolId": tool_idx,
                        "slotId": slot_info['ID'],
                        "materialName": slot_info['Material'],
                        "toolMaterialColor": f"#{slot_info['HEX']}",
                        "slotMaterialColor": f"#{slot_info['HEX']}"
                    })

            self.gcode.run_script_from_command("M400")
            self.gcode.run_script_from_command(f"SAVE_VARIABLE VARIABLE=print_leveling VALUE={leveling}")
            self.gcode.run_script_from_command(f"SAVE_VARIABLE VARIABLE=print_autopa VALUE={autopa}")

            try:
                atomic_write(FILE_CONFIG, json.dumps(tools, indent=2))
            except Exception as e:
                if self.lang == 'ru':
                    msg = f"Ошибка перезаписи FILE_CONFIG: {str(e)}"
                else:
                    msg = f"Error rewriting FILE_CONFIG: {str(e)}"
                raise gcmd.error(msg)

            if self.display:
                data = {
                    "fileName": fname,
                    "firstLayerInspection" : False,
                    "timeLapseVideo" : False,
                    "useMatlStation": True,
                    "levelingBeforePrint": bool(leveling),
                    "flowCalibration": bool(autopa),
                    "gcodeToolCnt": len(material_mappings),
                    "materialMappings": material_mappings
                }

                status_code2, response_data2 = self.zsend_post_request("/printGcode", send_data=data)
                if status_code2 == 200:
                    gcmd.respond_raw(f"Status: {response_data2.get('msg', 'OK')}")
                else:
                    gcmd.respond_raw(self._t('printing_error', response_data2))
            else:
                is_3mf = fname.lower().endswith('.3mf')
                fname = self.zmod._extract_3mf_gcode(fname, gcmd)
                try:
                    file_channel, bed_temp = self.find_t_code(fname)
                except OSError as e:
                    raise gcmd.error(f"Cannot read G-code file '{fname}': {e}")
                if file_channel >= len(tools):
                    raise gcmd.error(
                        f"File starts with T{file_channel}, but only {len(tools)} tool(s) are mapped")
                t_start = tools[file_channel] - 1
                used_fiz = sorted(set(tools[i] - 1 for i in used_idx) | {t_start})

                self.physical_pa = [99.0, 99.0, 99.0, 99.0]

                script = [
                    f"M140 S{bed_temp:.1f}",
                    "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=0",
                    "SET_HEATER_TEMPERATURE HEATER=extruder1 TARGET=0",
                    "SET_HEATER_TEMPERATURE HEATER=extruder2 TARGET=0",
                    "SET_HEATER_TEMPERATURE HEATER=extruder3 TARGET=0",
                    "_DISABLE_SENSOR",
                    "SET_PA_ADVANCE T0=99.0 T1=99.0 T2=99.0 T3=99.0 ENABLE=0",
                    "SET_FAN_M106P2 ADJUSTED=0 FACTOR=0",
                    "SET_FAN_M106 ADJUSTED=0 FACTOR=0",
                    "SDCARD_NO_FILAMENT_CHECK_EX CHECK=0",
                    "SDCARD_SET_NEED_CHECK_EX CHECK=0",
                ]

                for idx in range(len(tools)):
                    tool_val = tools[idx]
                    script.append(f"SDCARD_SET_GCODE_EX_USED_BASE INDEX={idx} EXTRUDER=T{idx}")
                    script.append(f"SDCARD_SET_GCODE_EX_USED_CHANGED INDEX={idx} EXTRUDER=T{tool_val-1}")

                script.append("SDCARD_SET_NEED_CHECK_EX CHECK=1")
                self.gcode.run_script_from_command("\n".join(script))

                # Если включен параметр autopa, запускаем подбор PA для всех используемых экструдеров
                if autopa == 1:
                    if self.lang == 'ru':
                        gcmd.respond_info("Auto PA: Запуск автоматического подбора PA перед печатью...")
                    else:
                        gcmd.respond_info("Auto PA: Starting automatic PA calibration before printing...")

                    script = []
                    for t_fiz in used_fiz:
                        script.append(f"_T_TEST_PA T_FIZ={t_fiz}")
                    script.append("M400")
                    self.gcode.run_script_from_command("\n".join(script))

                    self.set_autopa(gcmd)
                else:
                    # Продувка всех используемых экструдеров (кроме стартового)
                    save_variables = {} if self.save_variables == None else self.save_variables.allVariables
                    if save_variables.get('purge_all_extruders', 0) != 0:
                        for t_fiz in [t for t in used_fiz if t != t_start]:
                            self.gcode.run_script_from_command(f"_T_PREPARE T={t_fiz} BED_TEMP={bed_temp:.1f} FULL=1")

                script = [
                    f"_T_PREPARE T={t_start} BED_TEMP={bed_temp:.1f} FULL=0",
                    "M400",
                    f"SDCARD_PRINT_FILE FILENAME=\"{fname}\""
                ]
                if is_3mf:
                    self.zmod.update_metadata_async(fname, "\n".join(script))
                else:
                    self.gcode.run_script_from_command("\n".join(script))
        else:
            gcmd.respond_raw(self._t('no_response', json.dumps(response_data)))

    def _file_colors_key(self, fname, plate):
        try:
            mtime = os.path.getmtime(f"/usr/data/gcodes/{fname}")
        except OSError:
            mtime = None
        return (fname, plate, mtime)

    def find_t_code(self, filename):
        channel_num = 0
        bed_temp = 65.0

        pattern = re.compile(r'^T([1-9]?[0-9])')
        pattern_bed = re.compile(r'^M(?:140|190)\s*S(\d+(?:\.\d+)?)')

        found_t = False
        found_bed = False

        with open(f"{self.virtual_sd.sdcard_dirname}/{filename}", 'r', encoding='utf-8', errors='ignore') as file:
            self.zmod._throttle_reset()
            code_lines = 0
            for i, line in enumerate(file):
                if i % THROTTLE_LINES == 0:
                    self.zmod._throttle()
                stripped_line = line.strip()
                if not stripped_line or stripped_line[0] == ';':
                    continue
                code_lines += 1
                if code_lines > 3000:
                    break

                if not found_t:
                    match = pattern.match(stripped_line)
                    if match:
                        parsed_channel = int(match.group(1))
                        channel_num = parsed_channel if 0 <= parsed_channel < MAX_COLOR  else 0
                        found_t = True

                if not found_bed:
                    match_bed = pattern_bed.match(stripped_line)
                    if match_bed:
                        bed_temp = float(match_bed.group(1))
                        found_bed = True

                if found_t and found_bed:
                    break

        return channel_num, bed_temp

    def cmd_CHANGE_T_ZCOLOR(self, gcmd):
        save_variables = {} if self.save_variables == None else self.save_variables.allVariables
        one_based_indexes = (save_variables.get('color_menu_1_based', 0) != 0)

        gcmd.respond_raw("// action:prompt_end")
        fname = gcmd.get('FILENAME', '')
        if fname == '':
            raise gcmd.error(self._t('error_no_filename'))

        leveling = gcmd.get_int('LEVELING', 0)
        if leveling not in (0, 1):
            raise gcmd.error(self._t('error_leveling', leveling))

        autopa = gcmd.get_int('AUTOPA', 0)
        if autopa not in (0, 1):
            raise gcmd.error(self._t('error_autopa', autopa))

        if self.display:
            status_code, response_data = self.zsend_post_request("/detail")
        else:
            status_code, response_data = self.get_printer_data_detail()
        if status_code:
            allowed_tool_count = gcmd.get_int('ALLOWED_TOOL_COUNT', self.get_allowed_tool_count(gcmd))
            result = self.parse_printer_response(response_data)
#            gcmd.respond_raw(json.dumps(response_data, indent=2))

            default_values = [result[i]['ID'] if i < len(result) else result[-1]['ID'] for i in range(allowed_tool_count)] if result else [1] * allowed_tool_count
            tools = []
            for i in range(allowed_tool_count):
              tools += [gcmd.get_int(f"T{i}", int(default_values[i]))]

            for i, tool in enumerate(tools):
                if tool < 1 or tool > self.color_limit:
                    raise gcmd.error(self._t('error_tool', i, tool))

            ztool = gcmd.get_int('T', 0)
            if ztool < 0 or ztool >= allowed_tool_count:
                raise gcmd.error(self._t('error_tool', '', ztool))

            plate = self.zmod.get_plate(gcmd, fname)
            params = f"FILENAME=\"{fname}\" PLATE={plate} AUTOPA={autopa} LEVELING={leveling} ALLOWED_TOOL_COUNT={allowed_tool_count}"
            for i in range(allowed_tool_count):
                if i == ztool:
                    continue
                params += f" T{i}={tools[i]}"

            gcmd.respond_raw(f"// action:prompt_begin {self._t('prompt_material')}")
            gcmd.respond_raw(f"// action:prompt_text {fname}")

            gcmd.respond_raw(f"// action:prompt_text {self._t('prompt_map_color')}")

            tool_label = f"T{ztool}" if not one_based_indexes else f"Color {ztool+1}"
            gcmd.respond_raw(f"// action:prompt_text {tool_label}:")

            gcmd.respond_raw("// action:prompt_button_group_start")
            for slot in result:
                color_name = slot['Color'].replace('_', '/', 1) if slot['Color'].startswith('_') else ''
                btn_text = (
                    f"{slot['ID']}: "
                    f"{slot['Material']}{color_name}"
                )
                gcmd.respond_raw(
                    f"// action:prompt_button {btn_text}|"
                    f"SET_ZCOLOR T{ztool}={slot['ID']} {params}|{slot['HEX']}"
                )

            gcmd.respond_raw("// action:prompt_button_group_end")
            gcmd.respond_raw(
                f"// action:prompt_footer_button {self._t('cancel')}|"
                f"SET_ZCOLOR T{ztool}={tools[ztool]} {params}"
            )
            gcmd.respond_raw("// action:prompt_show")
        else:
            gcmd.respond_raw(self._t('no_response', json.dumps(response_data)))

    def cmd_RUN_ZCOLOR(self, gcmd):
        gcmd.respond_raw("// action:prompt_end")
        zslot = gcmd.get_int('SLOT', 0)
        if zslot < 1 or zslot > self.color_limit:
            raise gcmd.error(self._t('error_slot'))

        zhex = gcmd.get('HEX', '161616').upper()
        ztype = gcmd.get('TYPE', '').upper()
        hide = gcmd.get_int('HIDE', 0)

        if hide == 1:
            if self.display:
                status_code, response_data = self.zsend_post_request("/detail")
            else:
                status_code, response_data = self.get_printer_data_detail()
            if status_code:

                result = self.parse_printer_response(response_data)

                for slot in result:
                    if zslot == int(slot['ID']):
                        zhex = slot['HEX']
                        ztype = slot['Material']
                        break
            else:
                gcmd.respond_raw(self._t('no_response', json.dumps(response_data)))

        color_name = self.COLOR_MAPPING.get(zhex.lower(), zhex)

        if ztype not in self.valid_types:
            raise gcmd.error(self._t('error_type', ztype, ', '.join(self.valid_types[:-1])))

        gcmd.respond_raw(f"// action:prompt_begin {self._t('select_action')}")

        gcmd.respond_raw(f"// action:prompt_text {self._t('spool_info', zslot, ztype, color_name)}")

        gcmd.respond_raw("// action:prompt_button_group_start")
        gcmd.respond_raw(
            f"// action:prompt_button {self._t('change_color')}|"
            f"CHANGE_ZCOLOR SLOT={zslot} TYPE={ztype} HIDE={hide}|{zhex}"
        )
        gcmd.respond_raw(
            f"// action:prompt_button {self._t('change_type')}|"
            f"CHANGE_ZCOLOR SLOT={zslot} HEX={zhex} HIDE={hide}|primary"
        )

        gcmd.respond_raw(
            f"// action:prompt_button {self._t('grab')}|"
            f"_T_IN_ZCOLOR SLOT={zslot} NAPR=0 HIDE={hide}|primary"
        )
        gcmd.respond_raw(
            f"// action:prompt_button {self._t('load')}|"
            f"_T_IN_ZCOLOR SLOT={zslot} NAPR=1 HIDE={hide}|primary"
        )
        gcmd.respond_raw("// action:prompt_button_group_end")

        if hide == 0:
            gcmd.respond_raw(f"// action:prompt_footer_button {self._t('cancel')}|RESPOND TYPE=command MSG=action:prompt_end")
        else:
            gcmd.respond_raw("// action:prompt_footer_button OK|RESPOND TYPE=command MSG=action:prompt_end")
        gcmd.respond_raw("// action:prompt_show")

    def cmd_CHANGE_ZCOLOR(self, gcmd):
        gcmd.respond_raw("// action:prompt_end")
        hide = gcmd.get_int('HIDE', 0)
        zslot = gcmd.get_int('SLOT', 0)
        if zslot < 1 or zslot > self.color_limit:
            raise gcmd.error(self._t('error_slot'))

        zhex = gcmd.get('HEX', '').upper()
        ztype = gcmd.get('TYPE', '').upper()

        if not zhex and not ztype:
            raise gcmd.error(self._t('error_color_or_type'))

        if zhex and ztype:
            if ztype == '?':
                ztype = 'PLA'
            if ztype not in self.valid_types:
                raise gcmd.error(self._t('error_type', ztype, ', '.join(self.valid_types[:-1])))

            payload = {
                "cmd": "msConfig_cmd",
                "args": {
                    "slot": zslot,
                    "mt": ztype,
                    "rgb": f"#{zhex}"
                }
            }

            if self.display:
                status_code, response_data = self.zsend_post_request("/control", payload=payload)
            else:
                status_code, response_data = self.set_printer_data_detail(zslot, ztype, f"#{zhex}")
            if status_code == 200:
                if hide == 0:
                    self.cmd_GET_ZCOLOR(gcmd)
                else:
                    self.gcode.run_script_from_command(f"RUN_ZCOLOR SLOT={zslot} HIDE=1")
                gcmd.respond_raw(self._t('config_success'))
            else:
                gcmd.respond_raw(self._t('config_error', json.dumps(response_data)))
            return

        if ztype:
            if ztype == '?':
                ztype = 'PLA'
            if ztype not in self.valid_types:
                raise gcmd.error(self._t('error_type', ztype, ', '.join(self.valid_types[:-1])))

            gcmd.respond_raw(f"// action:prompt_begin {self._t('select_color')}")
            gcmd.respond_raw(f"// action:prompt_text {self._t('spool_info', zslot, ztype, '')}")
            gcmd.respond_raw("// action:prompt_button_group_start")
            counter = 0
            total_colors = len(self.COLOR_MAPPING)
            for hex_code, color_name in self.COLOR_MAPPING.items():
                color_name = color_name.replace('_', '', 1) if color_name.startswith('_') else '_'
                gcmd.respond_raw(
                    f"// action:prompt_button {color_name} |"
                    f"CHANGE_ZCOLOR SLOT={zslot} TYPE={ztype} HEX={hex_code} HIDE={hide}|{hex_code}"
                )
                counter += 1
                if counter % 8 == 0 and counter < total_colors:
                    gcmd.respond_raw("// action:prompt_button_group_end")
                    gcmd.respond_raw("// action:prompt_button_group_start")
            gcmd.respond_raw("// action:prompt_button_group_end")
            gcmd.respond_raw(f"// action:prompt_footer_button {self._t('cancel')}|RESPOND TYPE=command MSG=action:prompt_end")
            gcmd.respond_raw("// action:prompt_show")

        if zhex:
            color_name = self.COLOR_MAPPING.get(zhex.lower(), zhex)
            gcmd.respond_raw(f"// action:prompt_begin {self._t('select_type')}")
            gcmd.respond_raw(f"// action:prompt_text {self._t('spool_info', zslot, '', color_name)}")
            gcmd.respond_raw("// action:prompt_button_group_start")
            counter = 0

            display_types = [fil for fil in self.valid_types if fil not in self.hide_filament_types]

            total_materials = len(display_types) - 1  # Исключаем '?'
            for material in display_types[:-1]:  # Исключаем '?'
                gcmd.respond_raw(
                    f"// action:prompt_button {material}|"
                    f"CHANGE_ZCOLOR SLOT={zslot} TYPE={material} HEX={zhex} HIDE={hide}|{zhex}"
                )
                counter += 1
                if counter % 4 == 0 and counter < total_materials:
                    gcmd.respond_raw("// action:prompt_button_group_end")
                    gcmd.respond_raw("// action:prompt_button_group_start")
            gcmd.respond_raw("// action:prompt_button_group_end")
            gcmd.respond_raw(f"// action:prompt_footer_button {self._t('cancel')}|RESPOND TYPE=command MSG=action:prompt_end")
            gcmd.respond_raw("// action:prompt_show")

    # Идем в корзину
    def cmd_T_GOTO_TRASH(self, gcmd):
        active_t = self._get_active_extruder(None)
        if active_t < 0:
            active_t = 0
        t_config = self.get_filament_config_t(active_t)
        script = [
            "G1 X250 F12000",
            f"G1 Y{t_config.get('trash_y'):.3f} F24000",
            f"G1 X{t_config.get('trash_x'):.3f} F2400",
            "M400"
        ]
        self.gcode.run_script_from_command("\n".join(script))

    # Загрузка выгрузка филамента
    def cmd_T_IN_ZCOLOR(self, gcmd):
        gcmd.respond_raw("// action:prompt_end")
        nocolor = gcmd.get_int('NOCOLOR', 0)
        hide = gcmd.get_int('HIDE', 0)
        zslot = gcmd.get_int('SLOT', 0)
        bool_temp_wait = gcmd.get_int('TEMP_WAIT', 0)
        if zslot < 1 or zslot > self.color_limit:
            raise gcmd.error(self._t('error_slot'))

        slot_config = self.get_filament_config_t(zslot - 1)

        gcmd.respond_info(
            f"Slot {zslot} Config ({slot_config.get('filament_type', 'UNKNOWN')}):\n"
            f"  temp_manual:       {slot_config.get('temp_manual')}°C\n"
            f"  tube_length:       {slot_config.get('filament_tube_length')} mm\n"
            f"  trash_position:    X={slot_config.get('trash_x')} Y={slot_config.get('trash_y')} Z={slot_config.get('trash_z')}"
        )

        napr = gcmd.get_int('NAPR', 0)
        if napr not in (0, 1):
            raise gcmd.error(self._t('error_napr'))

        move_status = self.gcode_move.get_status(self.printer.get_reactor().monotonic())
        is_absolute = move_status.get('absolute_coordinates', True)
        if not is_absolute:
            self.gcode.run_script_from_command("G90")

        script = [
            "_DISABLE_SENSOR",
            f"_T_IN T={zslot-1}",
            "G1 X250 F12000",
            f"G1 Y{slot_config.get('trash_y'):.3f} F24000",
            f"G1 X{slot_config.get('trash_x'):.3f} F2400",
            "M400"
        ]
        self.gcode.run_script_from_command("\n".join(script))

        if napr == 1: # Загрузить
            self.gcode.run_script_from_command(f"_WAIT_TEMP T={zslot-1} EXTRUDER_TEMP={slot_config.get('temp_manual'):.3f} BED_TEMP=0 FROM=_T_IN_ZCOLOR")
            if slot_config.get('filament_tube_length')>150.0:
                script = [
                    "G92 E0",
                    "_DISABLE_SENSOR",
                    "G1 E150 F240",
                    "M400",
                    "_ENABLE_SENSOR"
                ]
                self.gcode.run_script_from_command("\n".join(script))
                tube = slot_config.get('filament_tube_length') - 150.0
            else:
                tube = slot_config.get('filament_tube_length')

            if bool_temp_wait == 1:
                temp_wait = slot_config.get('temp_wait')
            else:
                temp_wait = 0.0
            script = [
                "_DISABLE_SENSOR",
                "G92 E0",
                f"G1 E{tube:.3f} F240",
                "M400",
                "_ENABLE_SENSOR",
                f"M104.1 S{temp_wait:.3f} T{zslot-1}",
                "_T_OUT NO_Z=0"
            ]
            self.gcode.run_script_from_command("\n".join(script))

        if not is_absolute:
            self.gcode.run_script_from_command("G91")

        if nocolor == 0:
            if hide == 1:
                self.gcode.run_script_from_command(f"RUN_ZCOLOR SLOT={zslot} HIDE=1")
            else:
                self.gcode.run_script_from_command("COLOR")

    # Подготовка экструдера
    def cmd_T_PREPARE(self, gcmd):
        full = gcmd.get_int('FULL', 1)
        bed_temp = gcmd.get_float('BED_TEMP', 65.0)
        t = gcmd.get_int('T', 0)
        if t < 0 or t >= self.color_limit:
            raise gcmd.error(f"Error: T parameter must be between 0 and {self.color_limit - 1}, got {t}")

        slot_config = self.get_filament_config_t(t)

        gcmd.respond_info(
            f"T{t} ({slot_config.get('filament_type', 'UNKNOWN')}):\n"
            f"  temp (auto purge): {slot_config.get('temp')}°C\n"
            f"  temp_wait:         {slot_config.get('temp_wait')}°C\n"
            f"  drop_length:       {slot_config.get('filament_drop_length')} mm\n"
            f"  full_length:       {slot_config.get('filament_full_length')} mm\n"
            f"  trash_position:    X={slot_config.get('trash_x')} Y={slot_config.get('trash_y')} Z={slot_config.get('trash_z')}"
        )

        move_status = self.gcode_move.get_status(self.printer.get_reactor().monotonic())
        is_absolute = move_status.get('absolute_coordinates', True)
        if not is_absolute:
            self.gcode.run_script_from_command("G90")

        wiper_z = slot_config.get('wiper_z')

        script = [
            "SET_GCODE_VARIABLE MACRO=_WAIT_E_VARS VARIABLE=start_e0 VALUE=0",
            "SET_GCODE_VARIABLE MACRO=_WAIT_E_VARS VARIABLE=start_e1 VALUE=0",
            "SET_GCODE_VARIABLE MACRO=_WAIT_E_VARS VARIABLE=start_e2 VALUE=0",
            "SET_GCODE_VARIABLE MACRO=_WAIT_E_VARS VARIABLE=start_e3 VALUE=0",
            f"SET_GCODE_VARIABLE MACRO=_WAIT_E_VARS VARIABLE=len VALUE={slot_config.get('filament_full_length'):.3f}",
            "UPDATE_DELAYED_GCODE ID=_WAIT_E_CHECK DURATION=0",
            f"M140 S{bed_temp:.1f}",                            # Греем стол
            f"M104 S{slot_config.get('temp'):.3f} T{t}",        # Греем сопло
            "_DISABLE_SENSOR",
            f"_T_IN T={t}",                                     # Берем сопло
            "_ENABLE_SENSOR",
        ]
        if float(slot_config.get('filament_drop_length', 0)) != 0.0:
            script += [
                "G1 X250 F12000",                                   # Идем в корзину
                f"G1 Y{slot_config.get('trash_y'):.3f} F24000",
                f"G1 X{slot_config.get('trash_x'):.3f} F2400",
                "M400",
                f"_WAIT_TEMP T={t} EXTRUDER_TEMP={slot_config.get('temp'):.3f} BED_TEMP=0 FROM=_T_PREPARE",
                "SET_FAN_SPEED FAN=chamber_fan SPEED=0.000",        # Сливаем пластик
                "G92 E0",
                f"G1 E{slot_config.get('filament_drop_length'):.3f} F240",
                "M400",
                f"M106 P1 S{slot_config.get('fan_speed'):.3f}",
                "G92 E0",
                "G1 E-5 F240",
                "M400"
            ]
        script += [
            "G1 X250 F6000",                              # Идем к резинке
            f"_WIPER X={slot_config.get('wiper_x'):.3f} Y={slot_config.get('wiper_y'):.3f} Z={wiper_z:.3f} DROP={float(slot_config.get('filament_drop_length', 0))} START=1",
            "M114"
        ]
        if float(slot_config.get('filament_drop_length', 0)) == 0.0:
            script.append(f"_WAIT_TEMP T={t} EXTRUDER_TEMP={slot_config.get('temp'):.3f} BED_TEMP=0 FROM=_T_PREPARE")
            script.append(f"_WIPER X={slot_config.get('wiper_x'):.3f} Y={slot_config.get('wiper_y'):.3f} Z={wiper_z:.3f} DROP={float(slot_config.get('filament_drop_length', 0))} START=0")

        self.gcode.run_script_from_command("\n".join(script))

        if full == 1:
            self.gcode.run_script_from_command(f"_WAIT_TEMP T={t} EXTRUDER_TEMP={slot_config.get('temp_wait'):.3f} BED_TEMP={bed_temp:.1f} FROM=_T_PREPARE")
        else:
            self.gcode.run_script_from_command(f"M106 P1 S0\n_WAIT_TEMP T={t} EXTRUDER_TEMP={slot_config.get('temp'):.3f} BED_TEMP={bed_temp:.1f} FROM=_T_PREPARE")

        script = [
            "M106 P1 S0",
            "G1 Z10 F1200",
            "M400",
            "SET_FAN_SPEED FAN=chamber_fan SPEED=0.500",        # Включаем выдув
            "MUTE_MODE_DISABLE",
            "G1 Z5 F600",
            "M400"
        ]
        self.gcode.run_script_from_command("\n".join(script))

        if full == 1:
            self.gcode.run_script_from_command("_T_OUT")
        else:
            self.gcode.run_script_from_command(f"SDCARD_SET_CHANNEL CHANNEL={t}")

        if not is_absolute:
            self.gcode.run_script_from_command("G91")

    def cmd_T_SET_GCODE_OFFSET(self, gcmd):
        active_t = self._get_active_extruder(None)
        if active_t < 0:
            if self.lang == 'ru':
                gcmd.respond_info("Регулировка Z-Offset пропущена: экструдер не в голове или неопределен.")
            else:
                gcmd.respond_info("Z-Offset adjustment skipped: extruder not on head or undefined.")
            return

        z_param = gcmd.get_float('Z', None)
        z_adjust_param = gcmd.get_float('Z_ADJUST', None)

        if z_param is None and z_adjust_param is None:
            return

        try:
            with open(FFCONFIG + 'zoffset.json', 'r', encoding='utf-8') as file:
                raw = file.read()
                clean = re.sub(r'/\*.*?\*/', '', raw, flags=re.DOTALL)
                z_cfg = json.loads(clean)
        except Exception as e:
            if self.lang == 'ru':
                msg = f"Ошибка чтения zoffset.json: {str(e)}"
            else:
                msg = f"Error reading zoffset.json: {str(e)}"
            raise gcmd.error(msg)

        try:
            with open(FFCONFIG + 'extruder.json', 'r', encoding='utf-8') as file:
                raw_ext = file.read()
                clean_ext = re.sub(r'/\*.*?\*/', '', raw_ext, flags=re.DOTALL)
                ext_cfg = json.loads(clean_ext)
        except Exception as e:
            if self.lang == 'ru':
                msg = f"Ошибка чтения extruder.json: {str(e)}"
            else:
                msg = f"Error reading extruder.json: {str(e)}"
            raise gcmd.error(msg)

        # move_status = self.gcode_move.get_status(self.printer.get_reactor().monotonic())
        current_klipper_offset_z = self.gcode_move.homing_position[2]

        if z_param is not None:
            target_absolute_z = z_param
        else:
            target_absolute_z = current_klipper_offset_z + z_adjust_param

        try:
            tn_z = float(ext_cfg[f"t{active_t}_offset_z"])
            z_station_pos = float(ext_cfg.get("z_station_pos", -1.78))
        except KeyError as e:
            if self.lang == 'ru':
                msg = f"В extruder.json отсутствует калибровочный параметр: {str(e)}"
            else:
                msg = f"Missing calibration parameter in extruder.json: {str(e)}"
            raise gcmd.error(msg)

        base_calculated_z = tn_z - z_station_pos + self.plate_z + self.temp_z_offset()
        new_file_z_offset = target_absolute_z - base_calculated_z
        key_name = f"z_offset_t{active_t + 1}"
        z_cfg[key_name] = round(new_file_z_offset, 3)

        try:
            new_json_str = json.dumps(z_cfg, indent=3)
            atomic_write(FFCONFIG + 'zoffset.json', new_json_str + "\n/* Printer zoffset Config */")
        except Exception as e:
            if self.lang == 'ru':
                msg = f"Ошибка записи в zoffset.json: {str(e)}"
            else:
                msg = f"Error writing zoffset.json: {str(e)}"
            raise gcmd.error(msg)

    def cmd_T_CHANGE_FILAMENT(self, gcmd):
        t = gcmd.get_int('T', None)
        if t is None or t < 0 or t > 3:
            raise gcmd.error("Error: T parameter is required")

        gcmd.respond_raw(f"info T{t}")

        try:
            self.gcode.run_script_from_command("_B_CHANGE_FILAMENT")
        except Exception as e:
            if self.lang == 'ru':
                msg = f"!! Ошибка при смене филамента: {str(e)}\nВстаю на паузу"
            else:
                msg = f"!! Filament change error: {str(e)}\nPausing print"
            gcmd.respond_raw(f"{msg}")
            gcmd.respond_raw(f"tgalarm_photo {msg}")
            pause_resume = self.printer.lookup_object('pause_resume')
            pause_resume.send_pause_command()
            try:
                self.gcode.run_script_from_command("PAUSE")
            except Exception as e2:
                gcmd.respond_info(f"!! PAUSE error: {e2}.")

    def cmd_T_FIND_ANALOG(self, gcmd):
        t_param = gcmd.get_int('T', None)
        if t_param is None or t_param < 0 or t_param > 3:
            raise gcmd.error("Error: T parameter is required and must be between 0 and 3")

        script = [
            "SET_GCODE_VARIABLE MACRO=_WAIT_E_VARS VARIABLE=start_e0 VALUE=0",
            "SET_GCODE_VARIABLE MACRO=_WAIT_E_VARS VARIABLE=start_e1 VALUE=0",
            "SET_GCODE_VARIABLE MACRO=_WAIT_E_VARS VARIABLE=start_e2 VALUE=0",
            "SET_GCODE_VARIABLE MACRO=_WAIT_E_VARS VARIABLE=start_e3 VALUE=0",
            "UPDATE_DELAYED_GCODE ID=_WAIT_E_CHECK DURATION=0"
        ]
        self.gcode.run_script_from_command("\n".join(script))

        if self.lang == 'ru':
            gcmd.respond_raw(f"// Ищу аналог T{t_param}")
        else:
            gcmd.respond_raw(f"// Searching analog for T{t_param}")
        cmd_time = self.printer.get_reactor().monotonic()

        try:
            with open(FILE_CONFIG, 'r', encoding='utf-8') as file:
                tools = json.load(file)
        except Exception as e:
            if self.lang == 'ru':
                msg = f"Ошибка чтения FILE_CONFIG: {str(e)}"
            else:
                msg = f"Error reading FILE_CONFIG: {str(e)}"
            raise gcmd.error(msg)

        # Находим, какому логическому TG соответствует наш физический T
        # В массиве хранятся значения (физический_T + 1)
        current_tg = None
        for tg_idx, tool_val in enumerate(tools):
            if tool_val == (t_param + 1):
                current_tg = tg_idx
                break

        if current_tg is None:
            if self.lang == 'ru':
                msg = f"Физический T{t_param} не найден в текущем массиве инструментов конфигурации"
            else:
                msg = f"Physical T{t_param} not found in the current tool configuration array"

            raise gcmd.error(msg)

        # Читаем filament.json для определения типа и цвета пластика
        file_path = FFCONFIG + 'filament.json'
        try:
            with open(file_path, 'r', encoding='utf-8') as file:
                raw = file.read()
            clean = re.sub(r'/\*.*?\*/', '', raw, flags=re.DOTALL)
            filament_cfg = json.loads(clean)
        except Exception as e:
            if self.lang == 'ru':
                msg = f"Ошибка чтения filament.json: {str(e)}"
            else:
                msg = f"Error reading filament.json: {str(e)}"
            raise gcmd.error(msg)

        target_type = filament_cfg.get(f"ex{t_param}_filament_type")
        target_color = filament_cfg.get(f"ex{t_param}_filament_color")

        # Ищем аналог среди остальных физических экструдеров
        t_new = None
        for i in range(4):
            if i == t_param:
                continue

            # Проверяем совпадение типа и цвета
            if target_type is not None and target_color is not None and \
               filament_cfg.get(f"ex{i}_filament_type") == target_type and filament_cfg.get(f"ex{i}_filament_color") == target_color:
                # Проверяем наличие филамента по датчику
                has_filament = False
                if i < len(self.fd_sensors) and self.fd_sensors[i] is not None:
                    try:
                        has_filament = bool(self.fd_sensors[i].get_status(cmd_time).get('filament_detected', False))
                    except Exception:
                        pass

                if has_filament:
                    t_new = i
                    break

        if t_new is not None:
            if self.lang == 'ru':
                gcmd.respond_raw(f"// Найден аналог T{t_param} -> T{t_new}")
            else:
                gcmd.respond_raw(f"// Found analog T{t_param} -> T{t_new}")

            # Заменяем в массиве инструментов старый экструдер на новый
            # Меняем значение во всех строках/элементах, где оно ссылалось на старую голову
            for idx in range(len(tools)):
                if tools[idx] == (t_param + 1):
                    tools[idx] = t_new + 1

            try:
                atomic_write(FILE_CONFIG, json.dumps(tools, indent=2))
            except Exception as e:
                if self.lang == 'ru':
                    msg = f"Ошибка перезаписи FILE_CONFIG: {str(e)}"
                else:
                    msg = f"Error rewriting FILE_CONFIG: {str(e)}"
                raise gcmd.error(msg)

            script = [
                "SDCARD_NO_FILAMENT_CHECK_EX CHECK=0",
                "SET_PA_ADVANCE T0=99.0 T1=99.0 T2=99.0 T3=99.0 ENABLE=0",
            ]

            for idx in range(len(tools)):
                tool_val = tools[idx]
                script.append(f"SDCARD_SET_GCODE_EX_USED_BASE INDEX={idx} EXTRUDER=T{idx}")
                script.append(f"SDCARD_SET_GCODE_EX_USED_CHANGED INDEX={idx} EXTRUDER=T{tool_val-1}")
            self.gcode.run_script_from_command("\n".join(script))

            self.set_autopa(gcmd)

            script = [
                "SDCARD_SET_NEED_CHECK_EX CHECK=1",
                f"SDCARD_SET_CHANNEL CHANNEL={t_new}",
                f"_A_CHANGE_FILAMENT T={t_new} RESTORE_TEMP=1 RESTORE_POSITION=1"
            ]
            self.gcode.run_script_from_command("\n".join(script))
        else:
            if self.lang == 'ru':
                gcmd.respond_raw(f"// Аналог для T{t_param} не найден")
            else:
                gcmd.respond_raw(f"// Analog for T{t_param} not found")
            self.gcode.run_script_from_command(f"_PRINT_PAUSE_MOTION T={t_param}")

    def set_autopa(self, gcmd):
        pa0, pa1, pa2, pa3 = self.physical_pa
        pa_enable = 1 if any(pa != 99.0 for pa in [pa0, pa1, pa2, pa3]) else 0

        self.gcode.run_script_from_command(f"SET_PA_ADVANCE T0={pa0:.4f} T1={pa1:.4f} T2={pa2:.4f} T3={pa3:.4f} ENABLE={pa_enable}")
        gcmd.respond_raw(f"SET_PA_ADVANCE T0={pa0:.4f} T1={pa1:.4f} T2={pa2:.4f} T3={pa3:.4f} ENABLE={pa_enable}")

    def cmd_TEST_PA(self, gcmd):
        t_fiz = gcmd.get_int('T_FIZ', None)
        if t_fiz is None or t_fiz < 0 or t_fiz > 3:
            raise gcmd.error("Error: T_FIZ parameter is required and must be between 0 and 3")

        pa_min = gcmd.get_float('PA_MIN', self.pa_min)
        pa_max = gcmd.get_float('PA_MAX', self.pa_max)
        pa_count = gcmd.get_int('PA_COUNT', self.pa_count)
        if not (0.01 <= pa_min <= pa_max <= 0.1 and pa_max >= 0.02 and 1 <= pa_count <= 10):
            raise gcmd.error("Invalid parameters: PA_MIN must be >= 0.01, PA_MAX must be between 0.02 and 0.1, PA_MIN must be <= PA_MAX, and PA_COUNT must be between 1 and 10")

        save = gcmd.get_int('SAVE', 1)

        if t_fiz is None or t_fiz < 0 or t_fiz > 3:
            raise gcmd.error("Error: T_FIZ parameter is required and must be between 0 and 3")

        # Проверяем, есть ли уже посчитанный PA для этого физического экструдера
        if self.physical_pa[t_fiz] != 99.0 and save == 1:
            gcmd.respond_info(f"PA T{t_fiz}: {self.physical_pa[t_fiz]:.4f}")
            return

        gcmd.respond_info(f"PA T{t_fiz}: ...")

        slot_config = self.get_filament_config_t(t_fiz)

        if self.lang == 'ru':
            gcmd.respond_info(
                f"Конфиг T{t_fiz} ({slot_config.get('filament_type', 'UNKNOWN')}):\n"
                f"  Темп. продувки:    {slot_config.get('temp')}°C\n"
                f"  Темп. ожидания:    {slot_config.get('temp_wait')}°C\n"
                f"  Длина сброса:      {slot_config.get('filament_drop_length')} мм\n"
                f"  Позиция корзины:   X={slot_config.get('trash_x')} Y={slot_config.get('trash_y')} Z={slot_config.get('trash_z')}"
            )
        else:
            gcmd.respond_info(
                f"T{t_fiz} Config ({slot_config.get('filament_type', 'UNKNOWN')}):\n"
                f"  temp (auto purge): {slot_config.get('temp')}°C\n"
                f"  temp_wait:         {slot_config.get('temp_wait')}°C\n"
                f"  drop_length:       {slot_config.get('filament_drop_length')} mm\n"
                f"  trash_position:    X={slot_config.get('trash_x')} Y={slot_config.get('trash_y')} Z={slot_config.get('trash_z')}"
            )

        reactor = self.printer.get_reactor()
        status = self.toolhead.get_status(reactor.monotonic())
        old_accel = status['max_accel']
        old_scv = status['square_corner_velocity']
        old_user_accel = getattr(self.toolhead, 'user_max_accel', None)
        chamber_fan = self.printer.lookup_object('fan_generic chamber_fan')
        old_fan_speed = chamber_fan.get_status(reactor.monotonic())['speed']
        xy_disabled = False
        disabling_xy = False
        state_saved = False
        heating_started = False

        script = [
            "G90",
            "G1 X250 F12000",                                   # Идем в корзину
            f"G1 Y{slot_config.get('trash_y'):.2f} F24000",
            f"G1 X{slot_config.get('trash_x'):.2f} F2400",
            "M400",
            f"G1 Z{slot_config.get('trash_z'):.2f} F3000",
            f"_WAIT_TEMP T={t_fiz} EXTRUDER_TEMP={slot_config.get('temp'):.3f} BED_TEMP=0 FROM=_T_TEST_PA", # Греем сопло
            "SET_FAN_SPEED FAN=chamber_fan SPEED=0.000",        # Отключаем вентилятор на выдув из камеры
            "G92 E0",                                           # Готовим для теста
            "M83",
            "SET_VELOCITY_LIMIT ACCEL=5000",
            "SET_VELOCITY_LIMIT SQUARE_CORNER_VELOCITY=9",
            "M400"
        ]

        try:
            self.gcode.run_script_from_command("_DISABLE_SENSOR")
            try:
                self.gcode.run_script_from_command(f"_T_IN T={t_fiz}")
            finally:
                if not self.printer.is_shutdown():
                    self.gcode.run_script_from_command("_ENABLE_SENSOR")

            extruder = self.toolhead.get_extruder()
            old_pa = extruder.get_status(reactor.monotonic())['pressure_advance']
            self.gcode.run_script_from_command("SAVE_GCODE_STATE NAME=_T_TEST_PA_STATE")
            state_saved = True
            heating_started = True
            self.gcode.run_script_from_command("\n".join(script))
            disabling_xy = True
            self.gcode.run_script_from_command(
                "SET_PIN PIN=enable_pin_tmc_x VALUE=1.00\n"
                "SET_PIN PIN=enable_pin_tmc_y VALUE=1.00\nM400")
            xy_disabled = True
            disabling_xy = False

            # Сортированный ряд: pa_min, pa_min+0.005, ..., pa_max (шаг фиксирован)
            step_pa = 0.005
            sorted_vals = []
            v = pa_min
            while v <= pa_max + 1e-9:
                sorted_vals.append(round(v, 4))
                v += step_pa
            N = len(sorted_vals)

            # Зигзаг (один выше, один ниже), последним — максимум.
            # Для N=7: [0, 2, 1, 5, 3, 4, 6] → 0.010, 0.020, 0.015, 0.035, 0.025, 0.030, 0.040
            if N == 1:
                order = [0]
            elif N == 2:
                order = [0, 1]
            elif N == 3:
                order = [0, 2, 1]
            elif N == 4:
                order = [0, 2, 1, 3]
            else:
                order = [0, 2, 1, N - 2]
                order += list(range(3, N - 2))
                order.append(N - 1)

            test_values = [sorted_vals[i] for i in order]
            y_starts = [50.0 + i * 5.0 for i in range(N)]

            pass_minimums = []

            for pass_num in range(pa_count):
                if self.lang == 'ru':
                    gcmd.respond_info(f"Проход {pass_num + 1}/{pa_count}...")
                else:
                    gcmd.respond_info(f"Pass {pass_num + 1}/{pa_count}...")
                min_success = None

                for i, val in enumerate(test_values):
                    y = y_starts[i]

                    self.gcode.run_script_from_command(
                        f"SET_PRESSURE_ADVANCE EXTRUDER={extruder.get_name()} ADVANCE={val:.3f}\n"
                        f"G1 X40 Y{y:.3f} F30000\nM400")
                    if self.printer.is_shutdown():
                        raise gcmd.error("PA calibration interrupted")
                    # Печать тестового паттерна
                    script = [
                        "G1 F1080",
                        "G1 X60 E1.13573",
                        "G1 F10980",
                        "G1 X100 E2.27146",
                        "G1 F1080",
                        "G1 X120 E1.13573",
                        "G1 F1080",
                        "G1 X140 E1.13573",
                        "G1 F10980",
                        "G1 X180 E2.27146",
                        "G1 F1080",
                        "G1 X200 E1.13573",
                    ]
                    try:
                        self.pa_obj._pa_action_cmd.send([11, 666])
                        self.gcode.run_script_from_command("\n".join(script))
                    finally:
                        if not self.printer.is_shutdown():
                            try:
                                self.gcode.run_script_from_command("M400")
                            finally:
                                self.pa_obj._pa_action_cmd.send([0, 666])
                    if self.printer.is_shutdown():
                        raise gcmd.error("PA calibration interrupted")

                    # Даём МК завершить анализ перед чтением результата.
                    reactor.pause(reactor.monotonic() + 0.05)

                    # Опрос МК для получения оценки (0 или 9)
                    result = self.pa_obj._pa_value_get_cmd.send()
                    res_val = int(result["value"])

                    gcmd.respond_raw(f"// PA {val:.3f}: {'Ok' if res_val == 9 else '-'}")

                    # Ищем минимальное успешное значение в этом проходе
                    if res_val == 9:
                        if min_success is None or val < min_success:
                            min_success = val
                        # Меньшего значения в диапазоне нет.
                        if val == sorted_vals[0]:
                            break

                if min_success is not None:
                    pass_minimums.append(min_success)
                    gcmd.respond_raw(f"// Pass {pass_num + 1} minimum success: {min_success:.3f}")
                else:
                    gcmd.respond_raw(f"// Pass {pass_num + 1} failed to find any good PA value.")

        finally:
            if disabling_xy and not self.printer.is_shutdown():
                # Не перемещаем каретку при неизвестном состоянии драйверов.
                self.printer.invoke_shutdown("PA: incomplete XY driver disable")
            if not self.printer.is_shutdown():
                try:
                    if xy_disabled:
                        # Возвращаем виртуальные координаты до включения XY.
                        self.gcode.run_script_from_command("\n".join([
                            f"G1 Y{slot_config.get('trash_y'):.2f} F24000",
                            f"G1 X{slot_config.get('trash_x'):.2f} F2400",
                            "M400",
                            "SET_PIN PIN=enable_pin_tmc_x VALUE=0.00",
                            "SET_PIN PIN=enable_pin_tmc_y VALUE=0.00",
                            "M400"
                        ]))
                except Exception:
                    # При невозможности восстановить XY не разрешаем
                    # дальнейшие перемещения с неверными координатами.
                    logging.exception("PA: failed to restore XY")
                    self.printer.invoke_shutdown("PA: failed to restore XY")
                    raise
                finally:
                    if not self.printer.is_shutdown():
                        try:
                            if heating_started:
                                try:
                                    self.gcode.run_script_from_command(
                                        f"M104.1 T{t_fiz} S{slot_config.get('temp_wait'):.2f}")
                                finally:
                                    self.gcode.run_script_from_command(
                                        f"SET_FAN_SPEED FAN=chamber_fan SPEED={old_fan_speed:.6f}")
                        finally:
                            try:
                                if state_saved:
                                    self.gcode.run_script_from_command(
                                        f"SET_PRESSURE_ADVANCE EXTRUDER={extruder.get_name()} ADVANCE={old_pa:.6f}")
                            finally:
                                try:
                                    self.gcode.run_script_from_command(
                                        f"SET_VELOCITY_LIMIT ACCEL={old_accel:.6f} SQUARE_CORNER_VELOCITY={old_scv:.6f}")
                                    if old_user_accel is not None:
                                        self.toolhead.user_max_accel = old_user_accel
                                finally:
                                    if state_saved:
                                        self.gcode.run_script_from_command(
                                            "RESTORE_GCODE_STATE NAME=_T_TEST_PA_STATE MOVE=0")

        if self.printer.is_shutdown():
            raise gcmd.error("PA calibration interrupted")
        if not pass_minimums:
            raise gcmd.error("PA calibration failed: No successful values found in any pass.")

        # Среднее арифметическое минимальных успешных значений из каждого прохода
        final_pa = sum(pass_minimums) / len(pass_minimums)
        if save == 1:
            self.physical_pa[t_fiz] = round(final_pa, 4)
            gcmd.respond_info(f"PA T{t_fiz}: {self.physical_pa[t_fiz]:.4f}")
        else:
            self.gcode.run_script_from_command(f"_SHOW_MSG TITLE=PA MSG=\"PA T{t_fiz}: {round(final_pa, 4)}\"")

    def cmd_T_PREPARE_RESTORE(self, gcmd):
        start_print = gcmd.get_int('START_PRINT', 0)
        if start_print not in (0, 1):
            raise gcmd.error(f"START_PRINT must be 0 or 1, got {start_print}")

        # Если печать с родного экрана и не было сопоставления цветов, то выходим
        if start_print == 1 and not os.path.exists(FILE_CONFIG):
            return

        temp = gcmd.get_float('TEMP', 0.0, minval=0.)
        if start_print == 1 and temp <= 0.:
            raise gcmd.error("TEMP is required when START_PRINT=1")

        try:
            with open(FILE_CONFIG, 'r', encoding='utf-8') as file:
                tools = json.load(file)
        except Exception as e:
            if self.lang == 'ru':
                msg = f"Ошибка чтения FILE_CONFIG: {str(e)}"
            else:
                msg = f"Error reading FILE_CONFIG: {str(e)}"
            raise gcmd.error(msg)

        script = [
            "SET_PA_ADVANCE T0=99.0 T1=99.0 T2=99.0 T3=99.0 ENABLE=0",
            "SET_FAN_M106P2 ADJUSTED=0 FACTOR=0",
            "SET_FAN_M106 ADJUSTED=0 FACTOR=0",
            "SDCARD_NO_FILAMENT_CHECK_EX CHECK=0",
            "SDCARD_SET_NEED_CHECK_EX CHECK=0",
        ]

        for idx in range(len(tools)):
            tool_val = tools[idx]
            script.append(f"SDCARD_SET_GCODE_EX_USED_BASE INDEX={idx} EXTRUDER=T{idx}")
            script.append(f"SDCARD_SET_GCODE_EX_USED_CHANGED INDEX={idx} EXTRUDER=T{tool_val-1}")

        script.append("SDCARD_SET_NEED_CHECK_EX CHECK=1")

        # Прогрев экструдера, который будет использован первым после текущей позиции в файле
        if start_print == 1:
            file_tool = self.find_next_t_code()
            if file_tool is None:
                if self.lang == 'ru':
                    gcmd.respond_info("START_PRINT: команда TN в оставшейся части файла не найдена, прогрев пропущен")
                else:
                    gcmd.respond_info("START_PRINT: no TN command found in the rest of the file, heating skipped")
            else:
                if 0 <= file_tool < len(tools):
                    t_fiz = int(tools[file_tool]) - 1
                else:
                    t_fiz = file_tool
                if self.lang == 'ru':
                    gcmd.respond_info(f"START_PRINT: T{file_tool} -> T{t_fiz}, нагрев до {temp:.1f}")
                else:
                    gcmd.respond_info(f"START_PRINT: T{file_tool} -> T{t_fiz}, heating to {temp:.1f}")
                script.append(f"_WAIT_TEMP T={t_fiz} EXTRUDER_TEMP={temp:.1f} BED_TEMP=0 FROM=_T_PREPARE_RESTORE")

        self.gcode.run_script_from_command("\n".join(script))

    def find_next_t_code(self, max_lines=3000):
        """Ищет первую строку вида TN начиная с текущей позиции чтения файла Klipper.
        Возвращает N (номер экструдера в файле) или None."""
        vsd = self.virtual_sd
        path = vsd.file_path()
        if not path:
            return None
        position = max(int(vsd.file_position), 0)

        pattern = re.compile(rb'^T(\d+)(?!\d)')
        try:
            with open(path, 'rb') as file:
                if position > 0:
                    file.seek(position - 1)
                    if file.read(1) != b'\n':
                        file.readline()
                self.zmod._throttle_reset()
                code_lines = 0
                for i, line in enumerate(file):
                    if i % THROTTLE_LINES == 0:
                        self.zmod._throttle()
                    stripped_line = line.strip()
                    if not stripped_line or stripped_line[:1] == b';':
                        continue
                    code_lines += 1
                    if code_lines > max_lines:
                        break
                    match = pattern.match(stripped_line)
                    if match:
                        return int(match.group(1))
        except Exception:
            logging.exception("find_next_t_code")
            return None
        return None

    CALIB_LIFT_MM       = 3.0
    CALIB_FEED_SLOW     = 1200
    CALIB_FEED_FAST     = 12000
    CALIB_FEED_APPROACH = 12000

    def _call_estop_axis(self, gcmd, axis_name, target_val):
        estop_mux = self.printer.lookup_object(f"e_stop {axis_name.upper()}", None)
        if estop_mux is None:
            raise gcmd.error(
                f"[e_stop {axis_name.upper()}] not found")

        old_offset = estop_mux.position_offset
        try:
            estop_mux.position_offset = float(target_val)
            measured_pos = estop_mux.run_probe(gcmd)
        finally:
            estop_mux.position_offset = old_offset

        if measured_pos is None:
            raise gcmd.error(f"estop {axis_name}: run_probe вернул None")
        return measured_pos

    def _calculate_circle_center(self, x1, y1, x2, y2):
        return (x1 + x2) / 2.0, (y1 + y2) / 2.0

    def _safe_g1(self, x=None, y=None, z=None, feed=None):
        feed = self.CALIB_FEED_SLOW if feed is None else feed
        parts = []
        if z is not None:
            parts.append(f"G1 Z{z:.3f} F{self.CALIB_FEED_SLOW}")
        if x is not None and y is not None:
            parts.append(f"G1 X{x:.3f} Y{y:.3f} F{feed}")
        elif x is not None:
            parts.append(f"G1 X{x:.3f} F{feed}")
        elif y is not None:
            parts.append(f"G1 Y{y:.3f} F{feed}")
        if not parts:
            return
        parts.append("M400")
        self.gcode.run_script_from_command("\n".join(parts))

    def _reset_gcode_offset(self):
        self.gcode.run_script_from_command("_SET_GCODE_OFFSET_FAST X=0 Y=0 Z=0 MOVE=0 MOVE_SPEED=600 FROM=_T_CALIBRATE_EXTRUDERS\nM400")

    def _assert_zero_offset(self):
        try:
            homing = self.gcode_move.homing_position
            if not isinstance(homing, (list, tuple)):
                return
            n = min(len(homing), 3)   # только X, Y, Z
            deltas = [abs(float(homing[i])) for i in range(n)]
            if any(d > 1e-3 for d in deltas):
                self._reset_gcode_offset()
        except (AttributeError, TypeError, ValueError, IndexError):
            pass

    def _measure_xy_ring(self, gcmd, cx, cy, search):
        xp = self._call_estop_axis(gcmd, "X", cx + search)
        self._safe_g1(x=cx, y=cy)
        yp = self._call_estop_axis(gcmd, "Y", cy + search)
        self._safe_g1(x=cx, y=cy)
        xm = self._call_estop_axis(gcmd, "X", cx - search)
        self._safe_g1(x=cx, y=cy)
        ym = self._call_estop_axis(gcmd, "Y", cy - search)
        self._safe_g1(x=cx, y=cy)
        return self._calculate_circle_center(xp, yp, xm, ym)

    def _two_pass_measure(self, gcmd, nominal_x, nominal_y, z_p1, z_p2, hover, search):
        self._assert_zero_offset()

        # Pass 1
        self._safe_g1(x=nominal_x, y=nominal_y, feed=self.CALIB_FEED_FAST)
        z1 = self._call_estop_axis(gcmd, "Z", z_p1)
        hover1 = z1 + hover
        self._safe_g1(z=hover1)
        cx1, cy1 = self._measure_xy_ring(gcmd, nominal_x, nominal_y, search)
        gcmd.respond_raw(f"// 1: center=({cx1:.4f}, {cy1:.4f}) Z={z1:.4f}")

        # Pass 2
        lift_z = z1 + self.CALIB_LIFT_MM
        self._safe_g1(z=lift_z)
        self._safe_g1(x=cx1, y=cy1, feed=self.CALIB_FEED_APPROACH)
        z2 = self._call_estop_axis(gcmd, "Z", z_p2)
        hover2 = z2 + hover
        self._safe_g1(z=hover2)
        cx2, cy2 = self._measure_xy_ring(gcmd, cx1, cy1, search)
        gcmd.respond_raw(f"// 2: center=({cx2:.4f}, {cy2:.4f}) Z={z2:.4f}")

        return cx2, cy2, z2

    def _write_to_extruder_json(self, gcmd, results):
        file_path = FFCONFIG + 'extruder.json'
        try:
            with open(file_path, 'r', encoding='utf-8') as file:
                raw_content = file.read()
            clean_content = re.sub(r'/\*.*?\*/', '', raw_content,
                                   flags=re.DOTALL)
            extruder_cfg = json.loads(clean_content)

            for key, val in results.items():
                extruder_cfg[key] = round(float(val), 6)

            new_json_str = json.dumps(extruder_cfg, indent=3)
            atomic_write(file_path, new_json_str + "\n/* Printer Extruder Offset Config */")
            return True
        except Exception as e:
            if self.lang == 'ru':
                raise gcmd.error(f"Ошибка при записи результатов в extruder.json: {str(e)}")
            else:
                raise gcmd.error(f"Error writing results to extruder.json: {str(e)}")

    # Калибровка экструдеров
    def cmd_T_CALIBRATE_EXTRUDERS(self, gcmd):
        gcmd.respond_raw("// action:prompt_end")

        if self.lang == 'ru':
            gcmd.respond_info("Запуск автоматической калибровки экструдеров...")
        else:
            gcmd.respond_info("Starting automatic extruder calibration...")

        new_offsets = {}
        try:
            with open(FFCONFIG + 'extruder.json', 'r', encoding='utf-8') as file:
                clean_content = re.sub(r'/\*.*?\*/', '', file.read(), flags=re.DOTALL)
                ext_cfg = json.loads(clean_content)

                for i in range(self.color_limit):
                    for axis in ['x', 'y', 'z']:
                        key = f"t{i}_offset_{axis}"
                        if key in ext_cfg:
                            new_offsets[key] = float(ext_cfg[key])

            default_station_x = float(ext_cfg.get("x_station_pos", 28.500))
            default_station_y = float(ext_cfg.get("y_station_pos", 214.500))
        except Exception:
            for i in range(self.color_limit):
                for axis in ['x', 'y', 'z']:
                    new_offsets[f"t{i}_offset_{axis}"] = 0.0

            default_station_x = 28.500
            default_station_y = 214.500

        bed_temp    = gcmd.get_float('BED_TEMP',    65.0)
        search      = gcmd.get_float('SEARCH',      14.0)
        hover       = gcmd.get_float('HOVER',        0.6)
        safe_z      = gcmd.get_float('SAFE_Z',      10.0)

        ts_z_p1     = gcmd.get_float('TS_Z_P1',     -4.940)
        ts_z_p2     = gcmd.get_float('TS_Z_P2',     -3.000)
        t_z_p1      = gcmd.get_float('T_Z_P1',       0.060)
        t_z_p2      = gcmd.get_float('T_Z_P2',      -3.000)
        station_x   = gcmd.get_float('STATION_X',  default_station_x)
        station_y   = gcmd.get_float('STATION_Y',  default_station_y)
        extruder_x  = gcmd.get_float('EXTRUDER_X', 16.000)

        t_active = [
            gcmd.get_int('T0', 1),
            gcmd.get_int('T1', 1),
            gcmd.get_int('T2', 1),
            gcmd.get_int('T3', 1)
        ]

        # 0. Снять инструмент, HOME, обнулить offset
        script = [
            "_DISABLE_SENSOR",
            "G28",
            "G90",
            "BED_MESH_CLEAR FROM=_T_CALIBRATE_EXTRUDERS",
            "_SET_GCODE_OFFSET_FAST X=0 Y=0 Z=0 MOVE=0 MOVE_SPEED=600 FROM=_T_CALIBRATE_EXTRUDERS",
            "M400",
            f"_WAIT_TEMP T=0 EXTRUDER_TEMP=0 BED_TEMP={bed_temp:.1f} DELTA_BED=0.1 FROM=_T_CALIBRATE_EXTRUDERS",
            "SET_VELOCITY_LIMIT ACCEL=100",
            "M400",
        ]
        self.gcode.run_script_from_command("\n".join(script))

        # 1. Станция TS
        gcmd.respond_info("[CALIB] TS: ...")
        self._safe_g1(x=station_x, y=station_y, feed=self.CALIB_FEED_FAST)
        self._safe_g1(z=safe_z)

        ts_cx, ts_cy, ts_z = self._two_pass_measure(
            gcmd,
            nominal_x=station_x, nominal_y=station_y,
            z_p1=ts_z_p1, z_p2=ts_z_p2,
            hover=hover, search=search)

        gcmd.respond_info(f"[CALIB] TS: X={ts_cx:.4f} Y={ts_cy:.4f} Z={ts_z:.4f}")

        script = [
            "SET_VELOCITY_LIMIT ACCEL=20000",
            f"G1 Z{safe_z:.2f} F1200",
            "M400"
        ]
        self.gcode.run_script_from_command("\n".join(script))

        new_offsets["x_station_pos"] = ts_cx
        new_offsets["y_station_pos"] = ts_cy
        new_offsets["z_station_pos"] = ts_z

        # 2. Экструдеры
        for t_idx in range(self.color_limit):
            if t_idx < len(t_active) and t_active[t_idx] == 0:
                if self.lang == 'ru':
                    gcmd.respond_info(f"[CALIB] T{t_idx}: Пропущен (параметр T{t_idx}=0)")
                else:
                    gcmd.respond_info(f"[CALIB] T{t_idx}: Skipped (parameter T{t_idx}=0)")
                continue

            gcmd.respond_info(f"[CALIB] T{t_idx}: ...")

            self.gcode.run_script_from_command(f"_T_IN T={t_idx}")
            self._reset_gcode_offset()

            try:
                t_cfg      = self.get_filament_config_t(t_idx)
                purge_temp = t_cfg.get('temp', 240)
                temp_wait  = t_cfg.get('temp_wait', 140)
                trash_x    = t_cfg.get('trash_x',   275.0)
                trash_y    = t_cfg.get('trash_y',   254.0)
                wiper_x    = t_cfg.get('wiper_x',   266.50)
                wiper_y    = t_cfg.get('wiper_y',    13.80)
                wiper_z    = t_cfg.get('wiper_z',     1.0)
                drop_len   = max(t_cfg.get('filament_drop_length', 50.0), 50.0)
                fan_speed  = t_cfg.get('fan_speed', 255.0)

                script = [
                    "G1 X250 F12000",
                    f"G1 Y{trash_y:.3f} F24000",
                    f"G1 X{trash_x:.3f} F2400",
                    "M400",
                    f"_WAIT_TEMP T={t_idx} EXTRUDER_TEMP={purge_temp:.3f} BED_TEMP={bed_temp:.1f} FROM=_T_CALIBRATE_EXTRUDERS",
                    "G92 E0",
                    f"G1 E{drop_len:.3f} F240",
                    "M400",
                    f"M106 P1 S{fan_speed:.3f}",
                    "G92 E0",
                    "G1 E-5 F240",
                    "M400",
                    "G1 X250 F6000",
                    f"_WIPER X={wiper_x:.3f} Y={wiper_y:.3f} Z={wiper_z:.3f} DROP={float(t_cfg.get('filament_drop_length', 0))} CALIBRATE=1 START=1",
                    f"_WAIT_TEMP T={t_idx} EXTRUDER_TEMP={temp_wait:.3f} DELTA_T=0.5 BED_TEMP={bed_temp:.1f} DELTA_BED=0.1 FROM=_T_CALIBRATE_EXTRUDERS",
                    f"_WIPER X={wiper_x:.3f} Y={wiper_y:.3f} Z={wiper_z:.3f} DROP={float(t_cfg.get('filament_drop_length', 0))} CALIBRATE=1 START=0",
                    "M106 P1 S0",
                    f"G1 Z{safe_z:.2f} F1200",
                    "M400",
                    "SET_VELOCITY_LIMIT ACCEL=100",
                    "M400"
                ]
                self.gcode.run_script_from_command("\n".join(script))

                self._safe_g1(x=extruder_x, y=station_y, feed=self.CALIB_FEED_FAST)

                t_cx, t_cy, t_z = self._two_pass_measure(
                    gcmd,
                    nominal_x=extruder_x, nominal_y=station_y,
                    z_p1=t_z_p1, z_p2=t_z_p2,
                    hover=hover, search=search)

                new_offsets[f"t{t_idx}_offset_x"] = t_cx
                new_offsets[f"t{t_idx}_offset_y"] = t_cy
                new_offsets[f"t{t_idx}_offset_z"] = t_z

                gcmd.respond_info(f"[CALIB] T{t_idx}: X={t_cx:.6f} Y={t_cy:.6f} Z={t_z:.6f}")

            finally:
                script = [
                    "SET_VELOCITY_LIMIT ACCEL=20000",
                    f"G1 Z{safe_z:.2f} F1200",
                    "M400",
                    f"M104 S0 T{t_idx}"
                ]
                self.gcode.run_script_from_command("\n".join(script))
                try:
                    self.gcode.run_script_from_command("_T_OUT")
                except Exception:
                    pass

        script = [
            "M140 S0",
            "SET_IDLE_TIMEOUT TIMEOUT=600",
            "G1 Z100 F1200",
            "M400"
        ]
        self.gcode.run_script_from_command("\n".join(script))

        if self._write_to_extruder_json(gcmd, new_offsets):
            if self.lang == 'ru':
                gcmd.respond_info("Калибровка завершена.")
            else:
                gcmd.respond_info("Calibration complete.")

            gcmd.respond_raw(f"// T0: X={new_offsets['t0_offset_x']:.6f} Y={new_offsets['t0_offset_y']:.6f} Z={new_offsets['t0_offset_z']:.6f}")
            gcmd.respond_raw(f"// T1: X={new_offsets['t1_offset_x']:.6f} Y={new_offsets['t1_offset_y']:.6f} Z={new_offsets['t1_offset_z']:.6f}")
            gcmd.respond_raw(f"// T2: X={new_offsets['t2_offset_x']:.6f} Y={new_offsets['t2_offset_y']:.6f} Z={new_offsets['t2_offset_z']:.6f}")
            gcmd.respond_raw(f"// T3: X={new_offsets['t3_offset_x']:.6f} Y={new_offsets['t3_offset_y']:.6f} Z={new_offsets['t3_offset_z']:.6f}")


    # Калибровка парковочного положения по алгоритму родной прошивки
    def cmd_T_CALIBRATE_DOCK(self, gcmd):
        ru = self.lang == 'ru'
        t = gcmd.get_int('T', None, minval=0, maxval=3)
        confirm = gcmd.get_int('CONFIRM', 0, minval=0, maxval=1)
        cancel = gcmd.get_int('CANCEL', 0, minval=0, maxval=1)
        reactor = self.printer.get_reactor()
        now = reactor.monotonic()
        if (self.display or self.virtual_sd.is_active()
                or self.printer.lookup_object('print_stats').get_status(now)['state']
                in ('printing', 'paused')
                or self.printer.lookup_object('pause_resume').get_status(now)['is_paused']):
            raise gcmd.error("Калибровка доступна только в простое без родного экрана."
                             if ru else "Calibration requires idle mode without the stock screen.")

        if cancel:
            self.dock_calibration_tool = None
            gcmd.respond_raw("// action:prompt_end")
            return

        title = "Калибровка парковки" if ru else "Dock calibration"
        cancel_button = "Отмена" if ru else "Cancel"
        if t is None and not confirm and self.dock_calibration_tool is None:
            gcmd.respond_raw("// action:prompt_end")
            gcmd.respond_raw(f"// action:prompt_begin {title}")
            msg = ("Выберите экструдер. Убедитесь, что стол опущен и сопла остыли."
                   if ru else "Select a tool. Make sure the bed is lowered and the nozzles are cold.")
            gcmd.respond_raw(f"// action:prompt_text {msg}")
            for i in range(4):
                gcmd.respond_raw(f"// action:prompt_button T{i}|_T_CALIBRATE_DOCK T={i}")
            gcmd.respond_raw(f"// action:prompt_footer_button {cancel_button}|_T_CALIBRATE_DOCK CANCEL=1|secondary")
            gcmd.respond_raw("// action:prompt_show")
            return

        if (t is None or (confirm and self.dock_calibration_tool != t)
                or (not confirm and self.dock_calibration_tool is not None)):
            raise gcmd.error("Неверный этап калибровки. Отмените и начните заново."
                             if ru else "Invalid calibration stage. Cancel and start again.")

        probes = [self.printer.lookup_object(f"hd_home {axis}", None) for axis in ("X", "Y")]
        if not all(p is not None and callable(getattr(p, 'run_probe', None))
                   and hasattr(p, 'position_offset') for p in probes):
            raise gcmd.error("HDHOME X/Y недоступен." if ru else "HDHOME X/Y is unavailable.")
        if None in self.home_objs or None in self.grab_objs:
            raise gcmd.error("Датчики инструментов недоступны." if ru else "Tool sensors are unavailable.")
        for i in range(4):
            name = "extruder" if i == 0 else f"extruder{i}"
            status = self.printer.lookup_object(name).get_status(now)
            if status['target'] > 0 or status['temperature'] >= 50:
                raise gcmd.error("Отключите нагрев и дождитесь остывания всех сопел."
                                 if ru else "Turn off heating and allow all nozzles to cool.")

        if not confirm:
            if self._get_active_extruder(gcmd) != -1:
                raise gcmd.error("Все экструдеры должны быть припаркованы."
                                 if ru else "All tools must be parked.")
            self.gcode.run_script_from_command("M400\nM18\nMOTOR_RELEASE\nG4 P2000\nM400")
            self.dock_calibration_tool = t
            gcmd.respond_raw("// action:prompt_end")
            gcmd.respond_raw(f"// action:prompt_begin {title} T{t}")
            msg = (f"Вручную переместите каретку к T{t} до упора. Убедитесь, что стол опущен. Уберите руки из принтера."
                   if ru else f"Move the carriage by hand fully onto T{t}. Make sure the bed is lowered. Remove your hands from the printer.")
            gcmd.respond_raw(f"// action:prompt_text {msg}")
            gcmd.respond_raw(f"// action:prompt_footer_button {cancel_button}|_T_CALIBRATE_DOCK CANCEL=1|secondary")
            start = "Начать" if ru else "Start"
            gcmd.respond_raw(f"// action:prompt_footer_button {start}|_T_CALIBRATE_DOCK T={t} CONFIRM=1|primary")
            gcmd.respond_raw("// action:prompt_show")
            return

        if self.toolhead.get_status(now)['homed_axes']:
            raise gcmd.error("Координаты изменились. Отмените и начните заново."
                             if ru else "Coordinates have changed. Cancel and start again.")
        if not self._check_dock_seated(gcmd, t):
            raise gcmd.error(f"Установите каретку на T{t} до упора."
                             if ru else f"Seat the carriage fully onto T{t}.")

        suffix = "" if t == 0 else str(t)
        x_key, y_key = f"x_check_pos{suffix}", f"y_check_pos{suffix}"
        with open(FFCONFIG + 'extruder.json', 'r', encoding='utf-8') as file:
            ext_cfg = json.loads(re.sub(r'/\*.*?\*/', '', file.read(), flags=re.DOTALL))
        old_x, old_y = float(ext_cfg[x_key]), float(ext_cfg[y_key])
        start_y = 80.0 + 50.0 * t
        self.dock_calibration_tool = None
        gcmd.respond_raw("// action:prompt_end")

        try:
            self.gcode.run_script_from_command(
                "BED_MESH_CLEAR FROM=_T_CALIBRATE_DOCK\n"
                "MOTOR_GRAB\nG4 P1000\nMOTOR_GRAB2\nG4 P2000\nM400")
            if not self._check_dock_seated(gcmd, t):
                raise gcmd.error("Ошибка захвата." if ru else "Tool grab failed.")

            # Временные координаты; manual_move исключает G92, offset и коррекции.
            self.gcode.run_script_from_command(f"SET_KINEMATIC_POSITION X=295 Y={start_y}")
            self.toolhead.manual_move([245.0, None], 40.0)
            self.toolhead.wait_moves()
            reactor.pause(reactor.monotonic() + 0.1)
            if self._get_active_extruder(gcmd) != t:
                raise gcmd.error("Ошибка захвата." if ru else "Tool grab failed.")

            measured = []
            for i, (probe, approach, target) in enumerate(zip(
                    probes, ([5.0, None], [None, 35.0]), (-5.0, 0.0))):
                self.toolhead.manual_move(approach, 100.0)
                self.toolhead.wait_moves()
                old_offset = probe.position_offset
                try:
                    probe.position_offset = target
                    pos = probe.run_probe(gcmd)
                finally:
                    probe.position_offset = old_offset
                # При таймауте HDHOME может вернуть [9999, 0, 0].
                if not pos or not -5.0 < pos[0] < 5.0 or (i == 1 and not 0.0 < pos[1] < 35.0):
                    raise gcmd.error("Некорректный результат HDHOME."
                                     if ru else "Invalid HDHOME result.")
                measured.append(pos[i])

            park_x, park_y = 295.0 - measured[0], start_y - measured[1]
            self.toolhead.manual_move([240.0, None], 200.0)
            self.toolhead.manual_move([None, start_y], 200.0)
            self.toolhead.manual_move([295.0, None], 50.0)
            self.toolhead.wait_moves()
            reactor.pause(reactor.monotonic() + 0.1)
            if not self._check_dock_seated(gcmd, t):
                raise gcmd.error(f"T{t} не установлен в держатель."
                                 if ru else f"T{t} is not seated in its dock.")

            self.gcode.run_script_from_command("MOTOR_RELEASE\nG4 P2000\nMOTOR_STOP\nM400")
            self.toolhead.manual_move([240.0, None], 200.0)
            self.toolhead.wait_moves()
            reactor.pause(reactor.monotonic() + 0.1)
            if self._get_active_extruder(gcmd) != -1:
                raise gcmd.error("Каретка не пуста." if ru else "Carriage is not empty.")
        finally:
            # При ошибке не возвращаем инструмент вслепую и не открываем захват.
            self.active_tool_id = -2
            if not self.printer.is_shutdown():
                self.gcode.run_script_from_command("M18")

        self._write_to_extruder_json(gcmd, {x_key: park_x, y_key: park_y})
        self.active_tool_id = -1
        gcmd.respond_raw(f"// [DOCK CALIB] T{t}: HDHOME X={measured[0]:.6f} Y={measured[1]:.6f}")
        gcmd.respond_raw(f"// action:prompt_begin {title} T{t}")
        gcmd.respond_raw("// action:prompt_text " + ("Калибровка завершена." if ru else "Calibration complete."))
        for axis, old, new in (("X", old_x, park_x), ("Y", old_y, park_y)):
            delta_log = f"{new-old:+.6f}" if round(new-old, 6) else "0.000000"
            delta_ui = f"{new-old:+.3f}" if round(new-old, 3) else "0.000"
            gcmd.respond_raw(f"// [DOCK CALIB] {axis}: {old:.6f} -> {new:.6f}, delta={delta_log}")
            delta = "дельта" if ru else "delta"
            gcmd.respond_raw(f"// action:prompt_text {axis}: {old:.3f} -> {new:.3f} ({delta} {delta_ui})")
        close = "Закрыть" if ru else "Close"
        next_button = "Следующий" if ru else "Next"
        gcmd.respond_raw(f"// action:prompt_footer_button {close}|RESPOND TYPE=command MSG=action:prompt_end|secondary")
        gcmd.respond_raw(f"// action:prompt_footer_button {next_button}|_T_CALIBRATE_DOCK|primary")
        gcmd.respond_raw("// action:prompt_show")

def load_config(config):
    return zmod_color(config)
