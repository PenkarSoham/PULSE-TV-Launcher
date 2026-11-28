/* Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
   SPDX-License-Identifier: Apache-2.0 */
/* UI strings. Each row lists the languages in LANGS order; an empty cell falls back to English.
   Corrections from native speakers are welcome. */
const LANGS = ['en', 'tr', 'az', 'sv', 'hi', 'es', 'fr', 'de', 'it', 'ru', 'pt', 'pt-BR', 'ar', 'ja', 'zh', 'ko', 'he'];
const LANG_NAMES = ['English', 'Türkçe', 'Azərbaycanca', 'Svenska', 'हिन्दी', 'Español', 'Français', 'Deutsch', 'Italiano', 'Русский', 'Português', 'Português (Brasil)', 'العربية', '日本語', '中文', '한국어', 'עברית'];
const STRINGS = {
  morning: 'Good morning|Günaydın|Sabahınız xeyir|God morgon|सुप्रभात|Buenos días|Bonjour|Guten Morgen|Buongiorno|Доброе утро|Bom dia|Bom dia|صباح الخير|おはようございます|早上好|좋은 아침입니다|בוקר טוב',
  afternoon: 'Good afternoon|İyi günler|Günortanız xeyir|God eftermiddag|नमस्ते|Buenas tardes|Bon après-midi|Guten Tag|Buon pomeriggio|Добрый день|Boa tarde|Boa tarde|مساء الخير|こんにちは|下午好|좋은 오후입니다|צהריים טובים',
  evening: 'Good evening|İyi akşamlar|Axşamınız xeyir|God kväll|शुभ संध्या|Buenas noches|Bonsoir|Guten Abend|Buonasera|Добрый вечер|Boa noite|Boa noite|مساء الخير|こんばんは|晚上好|좋은 저녁입니다|ערב טוב',
  search: 'Search|Ara|Axtar|Sök|खोजें|Buscar|Rechercher|Suchen|Cerca|Поиск|Pesquisar|Pesquisar|بحث|検索|搜索|검색|חיפוש',
  settings: 'Settings|Ayarlar|Parametrlər|Inställningar|सेटिंग्स|Ajustes|Réglages|Einstellungen|Impostazioni|Настройки|Definições|Configurações|الإعدادات|設定|设置|설정|הגדרות',
  power: 'Power|Güç|Enerji|Ström|पावर|Encendido|Alimentation|Ein/Aus|Alimentazione|Питание|Energia|Energia|الطاقة|電源|电源|전원|הפעלה',
  panel: 'Control Panel|Kontrol Merkezi|İdarə paneli|Kontrollpanel|कंट्रोल पैनल|Panel de control|Centre de contrôle|Kontrollzentrum|Centro di controllo|Пульт управления|Painel de controlo|Central de controle|لوحة التحكم|コントロールパネル|控制面板|제어판|לוח בקרה',
  apps: 'Apps|Uygulamalar|Tətbiqlər|Appar|ऐप्स|Aplicaciones|Applications|Apps|App|Приложения|Aplicações|Apps|التطبيقات|アプリ|应用|앱|אפליקציות',
  other: 'Other Apps|Diğer Uygulamalar|Digər tətbiqlər|Andra appar|अन्य ऐप्स|Otras apps|Autres apps|Weitere Apps|Altre app|Другие приложения|Outras apps|Outros apps|تطبيقات أخرى|その他のアプリ|其他应用|기타 앱|אפליקציות נוספות',
  continue: 'Continue Watching|İzlemeye Devam Et|İzləməyə davam et|Fortsätt titta|देखना जारी रखें|Seguir viendo|Reprendre|Weiterschauen|Continua a guardare|Продолжить просмотр|Continuar a ver|Continuar assistindo|متابعة المشاهدة|続きを見る|继续观看|이어보기|המשך צפייה',
  recent: 'Recent Apps|Son Uygulamalar|Son tətbiqlər|Senaste appar|हाल के ऐप्स|Apps recientes|Apps récentes|Zuletzt verwendet|App recenti|Недавние|Apps recentes|Apps recentes|التطبيقات الأخيرة|最近のアプリ|最近使用|최근 앱|אפליקציות אחרונות',
  today: 'Today at a glance|Bugüne bakış|Bu gün|Idag|आज एक नज़र में|Hoy|Aujourd’hui|Heute|Oggi|Сегодня|Hoje|Hoje|لمحة اليوم|今日の情報|今日概览|오늘 한눈에|במבט מהיר',
  trending: 'Trending this week|Bu hafta trend|Bu həftənin trendi|Trendar i veckan|इस सप्ताह ट्रेंडिंग|Tendencias de la semana|Tendances de la semaine|Trends der Woche|Di tendenza|В тренде|Em alta esta semana|Em alta na semana|الرائج هذا الأسبوع|今週のトレンド|本周热门|이번 주 인기|פופולרי השבוע',
  movies: 'Movies you may like|Beğenebileceğiniz filmler|Bəyənə biləcəyiniz filmlər|Filmer för dig|आपके लिए फ़िल्में|Películas para ti|Films pour vous|Filmtipps|Film per te|Фильмы для вас|Filmes para si|Filmes para você|أفلام قد تعجبك|おすすめ映画|猜你喜欢的电影|추천 영화|סרטים בשבילך',
  series: 'Popular series|Popüler diziler|Məşhur seriallar|Populära serier|लोकप्रिय सीरीज़|Series populares|Séries populaires|Beliebte Serien|Serie popolari|Популярные сериалы|Séries populares|Séries populares|مسلسلات رائجة|人気シリーズ|热门剧集|인기 시리즈|סדרות פופולריות',
  top: 'Top rated movies|En yüksek puanlılar|Ən yüksək reytinqli|Högst betyg|सर्वश्रेष्ठ फ़िल्में|Mejor valoradas|Les mieux notés|Bestbewertet|I più votati|Лучшие фильмы|Mais bem avaliados|Mais bem avaliados|الأعلى تقييماً|高評価の映画|高分电影|평점 높은 영화|הסרטים המדורגים',
  youtube: 'Trending on YouTube|YouTube’da trend|YouTube trendləri|Trendar på YouTube|YouTube पर ट्रेंडिंग|Tendencias en YouTube|Tendances YouTube|YouTube-Trends|Tendenze YouTube|Тренды YouTube|Em alta no YouTube|Em alta no YouTube|الرائج على يوتيوب|YouTubeの急上昇|YouTube 热门|YouTube 인기|פופולרי ב-YouTube',
  prime: 'Popular on Prime Video|Prime Video’da popüler|Prime Video-da məşhur|Populärt på Prime Video|Prime Video पर लोकप्रिय|Popular en Prime Video|Populaire sur Prime Video|Beliebt bei Prime Video|Popolari su Prime Video|Популярно на Prime Video|Popular no Prime Video|Populares no Prime Video|الرائج على برايم فيديو|Prime Videoの人気作|Prime Video 热门|Prime Video 인기|פופולרי ב-Prime Video',
  netflix: 'Popular on Netflix|Netflix’te popüler|Netflix-də məşhur|Populärt på Netflix|Netflix पर लोकप्रिय|Popular en Netflix|Populaire sur Netflix|Beliebt bei Netflix|Popolari su Netflix|Популярно на Netflix|Popular na Netflix|Populares na Netflix|الرائج على نتفليكس|Netflixの人気作|Netflix 热门|Netflix 인기|פופולרי ב-Netflix',
  shutdown: 'Shut down|Kapat|Söndür|Stäng av|शट डाउन|Apagar|Éteindre|Herunterfahren|Spegni|Выключить|Encerrar|Desligar|إيقاف التشغيل|シャットダウン|关机|종료|כיבוי',
  restart: 'Restart|Yeniden başlat|Yenidən başlat|Starta om|रीस्टार्ट|Reiniciar|Redémarrer|Neu starten|Riavvia|Перезагрузить|Reiniciar|Reiniciar|إعادة التشغيل|再起動|重启|다시 시작|הפעלה מחדש',
  cancel: 'Cancel|İptal|Ləğv et|Avbryt|रद्द करें|Cancelar|Annuler|Abbrechen|Annulla|Отмена|Cancelar|Cancelar|إلغاء|キャンセル|取消|취소|ביטול',
  done: 'Done|Tamam|Hazır|Klar|हो गया|Listo|Terminé|Fertig|Fatto|Готово|Concluído|Concluído|تم|完了|完成|완료|סיום',
  next: 'Next|İleri|Növbəti|Nästa|आगे|Siguiente|Suivant|Weiter|Avanti|Далее|Seguinte|Avançar|التالي|次へ|下一步|다음|הבא',
  back: 'Back|Geri|Geri|Tillbaka|वापस|Atrás|Retour|Zurück|Indietro|Назад|Voltar|Voltar|رجوع|戻る|返回|뒤로|חזרה',
  update: 'Update now|Şimdi güncelle|İndi yenilə|Uppdatera nu|अभी अपडेट करें|Actualizar ahora|Mettre à jour|Jetzt aktualisieren|Aggiorna ora|Обновить сейчас|Atualizar agora|Atualizar agora|حدّث الآن|今すぐ更新|立即更新|지금 업데이트|עדכן עכשיו',
  later: 'Later|Daha sonra|Sonra|Senare|बाद में|Más tarde|Plus tard|Später|Più tardi|Позже|Mais tarde|Depois|لاحقاً|後で|稍后|나중에|אחר כך',
  language: 'Language|Dil|Dil|Språk|भाषा|Idioma|Langue|Sprache|Lingua|Язык|Idioma|Idioma|اللغة|言語|语言|언어|שפה',
  appearance: 'Appearance|Görünüm|Görünüş|Utseende|रूप|Apariencia|Apparence|Darstellung|Aspetto|Оформление|Aparência|Aparência|المظهر|外観|外观|화면 스타일|מראה',
  wallpaper: 'Wallpaper|Duvar kâğıdı|Divar kağızı|Bakgrund|वॉलपेपर|Fondo|Fond d’écran|Hintergrund|Sfondo|Обои|Fundo|Papel de parede|الخلفية|壁紙|壁纸|배경화면|טפט',
  profiles: 'Profiles|Profiller|Profillər|Profiler|प्रोफ़ाइल|Perfiles|Profils|Profile|Profili|Профили|Perfis|Perfis|الملفات الشخصية|プロフィール|用户档案|프로필|פרופילים',
  updates: 'Updates|Güncellemeler|Yeniləmələr|Uppdateringar|अपडेट|Actualizaciones|Mises à jour|Updates|Aggiornamenti|Обновления|Atualizações|Atualizações|التحديثات|アップデート|更新|업데이트|עדכונים',
  about: 'About|Hakkında|Haqqında|Om|जानकारी|Acerca de|À propos|Über|Informazioni|О системе|Acerca|Sobre|حول|情報|关于|정보|אודות',
};
let LANGUAGE = 'en';
function t(key) {
  const row = STRINGS[key];
  if (!row) return key;
  const cells = row.split('|');
  return cells[LANGS.indexOf(LANGUAGE)] || cells[0];
}
