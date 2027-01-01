{ lib, mosaicSelected, ... }:

let
  inherit ((import ../../versions).roles.browser) name;
  docx = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
in
{
  programs.${name} = {
    package = lib.mkIf (mosaicSelected ? ${name}) mosaicSelected.${name};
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

  xdg.mime.enable = true;
}
