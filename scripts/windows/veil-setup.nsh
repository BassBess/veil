!include nsDialogs.nsh

Var VeilDetection
Var VeilEssential
Var VeilReady
Var VeilSetupSize

!macro VEIL_SETUP_LANGUAGES
  LangString VeilTitle ${LANG_ENGLISH} "Set up Veil"
  LangString VeilSubtitle ${LANG_ENGLISH} "Choose how you want to install Veil."
  LangString VeilEssentialTitle ${LANG_ENGLISH} "Essential"
  LangString VeilEssentialText ${LANG_ENGLISH} "Install Veil now. Enable automatic detection later."
  LangString VeilSizeLabel ${LANG_ENGLISH} "Installer download"
  LangString VeilSizeUnavailable ${LANG_ENGLISH} "Size unavailable"
  LangString VeilReadyTitle ${LANG_ENGLISH} "Ready to use (Recommended)"
  LangString VeilReadyText ${LANG_ENGLISH} "Automatic detection in multiple languages for everyday use."
  LangString VeilModelSize ${LANG_ENGLISH} "Additional detection download"
  LangString VeilAdvancedTitle ${LANG_ENGLISH} "Advanced (Unavailable)"
  LangString VeilAdvancedText ${LANG_ENGLISH} "Additional AI detection. Requires more storage and computing resources."
  LangString VeilPrivacy ${LANG_ENGLISH} "Your documents stay on your device."
  LangString VeilFirstLaunch ${LANG_ENGLISH} "Ready to use downloads detection files when you first open Veil."
  LangString VeilInstall ${LANG_ENGLISH} "Install Veil"

  LangString VeilTitle ${LANG_FRENCH} "Configurer Veil"
  LangString VeilSubtitle ${LANG_FRENCH} "Choisissez comment installer Veil."
  LangString VeilEssentialTitle ${LANG_FRENCH} "Essentiel"
  LangString VeilEssentialText ${LANG_FRENCH} "Installez Veil maintenant. Activez la détection automatique plus tard."
  LangString VeilSizeLabel ${LANG_FRENCH} "Téléchargement de l’application"
  LangString VeilSizeUnavailable ${LANG_FRENCH} "Taille indisponible"
  LangString VeilReadyTitle ${LANG_FRENCH} "Prêt à l’emploi (recommandé)"
  LangString VeilReadyText ${LANG_FRENCH} "Détection automatique multilingue pour un usage quotidien."
  LangString VeilModelSize ${LANG_FRENCH} "Téléchargement de la détection"
  LangString VeilAdvancedTitle ${LANG_FRENCH} "Avancé (indisponible)"
  LangString VeilAdvancedText ${LANG_FRENCH} "Détection IA supplémentaire. Exige plus d’espace et de ressources."
  LangString VeilPrivacy ${LANG_FRENCH} "Vos documents restent sur votre appareil."
  LangString VeilFirstLaunch ${LANG_FRENCH} "Prêt à l’emploi télécharge la détection à la première ouverture."
  LangString VeilInstall ${LANG_FRENCH} "Installer Veil"
!macroend

Function VeilChoiceCreate
  Call SkipIfPassive
  !insertmacro MUI_HEADER_TEXT "$(VeilTitle)" "$(VeilSubtitle)"
  nsDialogs::Create 1018
  Pop $0
  ${If} $0 == error
    Abort
  ${EndIf}

  StrCpy $VeilSetupSize "$(VeilSizeUnavailable)"
  ClearErrors
  FileOpen $0 "$EXEPATH" r
  ${IfNot} ${Errors}
    FileSeek $0 0 END $1
    FileClose $0
    IntOp $1 $1 + 500000
    IntOp $1 $1 / 1000000
    StrCpy $VeilSetupSize "$1 MB"
  ${EndIf}
  GetDlgItem $0 $HWNDPARENT 1
  SendMessage $0 ${WM_SETTEXT} 0 "STR:$(VeilInstall)"

  ${NSD_CreateGroupBox} 0 0 100% 36u ""
  Pop $0
  ${NSD_CreateRadioButton} 8u 5u 92% 10u "$(VeilEssentialTitle)"
  Pop $VeilEssential
  ${NSD_OnClick} $VeilEssential VeilChooseEssential
  ${NSD_CreateLabel} 20u 16u 90% 9u "$(VeilEssentialText)"
  Pop $0
  ${NSD_CreateLabel} 20u 25u 90% 9u "$(VeilSizeLabel) · $VeilSetupSize"
  Pop $0
  SetCtlColors $0 385673 transparent

  ${NSD_CreateGroupBox} 0 39u 100% 36u ""
  Pop $0
  ${NSD_CreateRadioButton} 8u 44u 92% 10u "$(VeilReadyTitle)"
  Pop $VeilReady
  ${NSD_OnClick} $VeilReady VeilChooseReady
  ${NSD_CreateLabel} 20u 55u 90% 9u "$(VeilReadyText)"
  Pop $0
  ${NSD_CreateLabel} 20u 64u 90% 9u "$(VeilModelSize) · ${VEIL_STANDARD_MB} MB"
  Pop $0
  SetCtlColors $0 385673 transparent

  ${NSD_CreateGroupBox} 0 78u 100% 29u ""
  Pop $0
  ${NSD_CreateRadioButton} 8u 83u 92% 10u "$(VeilAdvancedTitle)"
  Pop $0
  EnableWindow $0 0
  ${NSD_CreateLabel} 20u 94u 90% 10u "$(VeilAdvancedText)"
  Pop $0
  ${NSD_CreateLabel} 0 113u 100% 9u "$(VeilPrivacy)"
  Pop $0
  ${NSD_CreateLabel} 0 125u 100% 9u "$(VeilFirstLaunch)"
  Pop $0
  SetCtlColors $0 385673 transparent

  ${If} $VeilDetection == "essential"
    ${NSD_Check} $VeilEssential
    ${NSD_SetFocus} $VeilEssential
  ${Else}
    ${NSD_Check} $VeilReady
    ${NSD_SetFocus} $VeilReady
  ${EndIf}
  nsDialogs::Show
FunctionEnd

Function VeilChooseEssential
  Pop $0
  StrCpy $VeilDetection "essential"
  ${NSD_Check} $VeilEssential
  ${NSD_Uncheck} $VeilReady
FunctionEnd

Function VeilChooseReady
  Pop $0
  StrCpy $VeilDetection "ready"
  ${NSD_Check} $VeilReady
  ${NSD_Uncheck} $VeilEssential
FunctionEnd

Function VeilChoiceLeave
  ${NSD_GetState} $VeilEssential $0
  ${If} $0 == ${BST_CHECKED}
    StrCpy $VeilDetection "essential"
  ${Else}
    StrCpy $VeilDetection "ready"
  ${EndIf}
FunctionEnd

!macro NSIS_HOOK_POSTINSTALL
  ${If} $VeilDetection != ""
    WriteINIStr "$INSTDIR\veil-setup.ini" "setup" "detection" "$VeilDetection"
    ${If} $LANGUAGE == ${LANG_FRENCH}
      WriteINIStr "$INSTDIR\veil-setup.ini" "setup" "language" "fr"
    ${Else}
      WriteINIStr "$INSTDIR\veil-setup.ini" "setup" "language" "en"
    ${EndIf}
  ${EndIf}
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  ${If} $UpdateMode <> 1
    Delete "$INSTDIR\veil-setup.ini"
    RMDir "$INSTDIR"
  ${EndIf}
!macroend
