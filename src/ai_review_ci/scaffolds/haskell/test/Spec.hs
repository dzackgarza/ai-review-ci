module Main (main) where

import qualified PlanSpec
import Test.Tasty (defaultMain)

main :: IO ()
main = defaultMain (PlanSpec.tests)
