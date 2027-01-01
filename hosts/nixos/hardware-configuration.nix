# Portable source tree. install.sh replaces this module only in its private snapshot.
{ ... }: {
  assertions = [{
    assertion = false;
    message = "Аппаратный профиль не создан. Запусти bash install.sh --check или sudo bash install.sh.";
  }];
}
