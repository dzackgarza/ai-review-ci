module

public import MathlibProbe.Leaf

namespace MathlibProbe

public theorem user_id (n : Nat) : n + 0 + 0 = n := by simp only [leaf_id]

end MathlibProbe
