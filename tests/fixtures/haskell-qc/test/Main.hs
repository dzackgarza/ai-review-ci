module Main (main) where

import Control.Monad (unless)
import System.Process (readProcess)

main :: IO ()
main = do
  actual <- readProcess "qc-haskell-fixture" [] ""
  unless (actual == "fixture output\n") $
    fail ("unexpected executable output: " <> show actual)
