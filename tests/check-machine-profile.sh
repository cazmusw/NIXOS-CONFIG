#!/usr/bin/env bash
# No authorization, no production service, no host rebuild or activation.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")"
printf '%s\n' 'Проверка поведения профиля только на одноразовых данных, не на действующей NixOS.'
python3 -B -m unittest -v \
  test_project_transaction.Transactions.test_unprotected_installed_fixture_never_counts_as_verified_profile \
  test_project_transaction.Transactions.test_profile_changes_invalidate_candidate_and_replacement_not_written_back \
  test_project_transaction.Transactions.test_refuse_privileged_client_or_any_apply
