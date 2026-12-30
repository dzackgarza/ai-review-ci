module PlanSpec (tests) where

import qualified Hedgehog as H
import qualified Hedgehog.Gen as Gen
import qualified Hedgehog.Range as Range
import Test.Tasty (TestTree, testGroup)
import qualified Test.Tasty.Hedgehog as TH
import Test.Tasty.HUnit (testCase, (@?=))
import qualified Test.Tasty.QuickCheck as TQ

tests :: TestTree
tests = testGroup "PlanSpec"
  [ testCase "unit" (1 + 1 @?= (2 :: Int))
  , TH.testProperty "hedgehog" $ H.property $ do
      value <- H.forAll (Gen.int (Range.linear 0 100))
      H.assert (value >= 0)
  , TQ.testProperty "quickcheck" (\values -> reverse (reverse values) == (values :: [Int]))
  ]
