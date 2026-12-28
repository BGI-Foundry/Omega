; Regression test for OMEGA-612 / PeTTa#325: importing Omega must not require
; credentials for PeTTa's unused OpenAI client.
;
; openai_env.py is kept out of ./lib: importing it adds its directory to the
; Python path, where ./lib/utils.py would shadow Omega's src/utils.py.
!(import! &self ./res/openai_env.py)
!(py-call (openai_env.unset_openai_credentials))

; Initialize the library paths as run.metta does, which is run from the PeTTa
; root. PeTTa resolves library paths against both the process working directory
; and its own working_dir, so set both. The Omega checkout under test is then
; found in ./repos and registered by git-import! instead of being cloned.
!(test (progn (translatePredicate (chdir "../.."))
              (translatePredicate (asserta (Predicate (working_dir "."))))
              (translatePredicate (exists_file "./repos/Omega/lib_omega.metta"))
              True)
       True)
!(test (import! &self (library lib_import)) True)
!(test (git-import! "https://github.com/singnet/Omega.git") True)

; A failed import! does not raise an error, it only returns no result.
!(test (import! &self (library Omega lib_omega)) True)

; Failures of the imports nested in lib_omega are not reported by the import
; above, so check that functions they define can be called: py-str comes from
; src/utils and HandleError from src/loop, one of the last modules loaded.
!(test (py-str ("provider=" OpenAI)) provider=OpenAI)
!(test (HandleError no-error ()) False)
