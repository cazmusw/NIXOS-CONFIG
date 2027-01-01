{ lib, mosaicSelected, mosaicDeclared, ... }:

let
  key=(import ../../versions).programs.firefox or null;
  docx = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
in
{
  programs.firefox = lib.mkIf (key != null) {
    package = mosaicSelected.${key} or mosaicDeclared.${key};
    enable = true;

    policies.Handlers = {
      mimeTypes.${docx} = {
        action = "saveToDisk";
        ask = false;
      };

      extensions.docx = {
        action = "saveToDisk";
        ask = false;
      };
    };
  };

  xdg.mime = {
    enable = true;

    defaultApplications = {
      ${docx} = "wordcraft.desktop";
      "application/msword" = "wordcraft.desktop";
    };
  };
}
