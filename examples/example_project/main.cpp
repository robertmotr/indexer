#include "shapes.h"
#include <cstdio>
 
int main() {
  geo::Circle c(1.0);
  geo::Rect r(2.0, 3.0);
  std::vector<const geo::Shape *> all{&c, &r};
  for (const geo::Shape *s : all)
    std::printf("%s: %f\n", s->name().c_str(), s->area());
  std::printf("total: %f\n", geo::totalArea(all));
}